"""Records at several saved locations, one after the other: the stage goes to a place, a recording is made there with the settings
of that place, and then the next place follows.

What is recorded at a place is kept with the location (`Location.record`): the kind of recording, its duration or its depths, laser
power and gain. Imaging region, piezo layers and phase offset are the same for all. Each place gets a recording of its own, with its own
stack IDs and files; its .ini and `location` in its _acq.json say which place it is and to which series it belongs. Between two
recordings the scanner stands and the shutter is closed, so the tissue gets no light on the way. Moves are those of a go-to: x, y and
fine z only, up first and the last part from above.

With `drift` each place is looked at in live view before its recording, and the stage follows the tissue (drift.py). A place can have a stimulation of its own
(`record["opto"]`: a plan and the rounds in which it is played), for example uncaging at some spines in the second round. As soon as one place has one, the plan
of the Stimulation page is not played at the others.

Everything but the moves happens in poll(), in the thread that also starts and stops recordings.
"""

from __future__ import annotations

import copy
import threading
import time
from dataclasses import replace

from ..journal import commands
from ..opto import OptoPlan
from . import drift
from .finder import deeper
from .stage import depth
from .stagejob import Cancelled, StageJob

MOVE_S = 3.0  # about, for the estimate only: the way, and starting and ending a recording
KINDS = {"time": ("time", "stacks"), "z": ("z", "stacks"), "stacks": ("time_z", "stacks"), "depths": ("time_z", "depths")}


def stimulation(record: dict, number: int) -> OptoPlan | None:
    """The plan of its own that a place has, in the round with this number (from 1); None: it has none."""
    own = record.get("opto")
    if not own:
        return None
    first, last = own["rounds"]
    return OptoPlan.from_dict(own["plan"]) if first <= number <= last else OptoPlan()


def rounds_wrong(place, rounds: int) -> str:
    """Why the stimulation of this place would never be played."""
    own = place.record.get("opto")
    return f"Its stimulation is for round {own['rounds'][0]}, but there {'are' if rounds > 1 else 'is'} only {rounds}." if own and own["rounds"][0] > rounds else ""


def shifted(plan: OptoPlan, by) -> OptoPlan:
    """All targets moved by so many pixels."""
    return OptoPlan(plan.name, [replace(t, x=t.x + float(by[0]), y=t.y + float(by[1])) for t in plan.targets], list(plan.events))


def present_settings(e, at: dict) -> dict:
    """What a new location gets: the settings of the Acquire page, and the power and gain of now. The range of the z series stays
    if this place lies in it; otherwise it is moved, so that this depth is its middle."""
    a, z = e.cfg["acquisition"], e.cfg["zseries"]
    kind = next(k for k, v in KINDS.items() if v == (a["type"], z["order"] if a["type"] == "time_z" else "stacks"))
    start, stop = z["start_um"], z["stop_um"]
    if start is not None and stop is not None and not min(start, stop) <= depth(at) <= max(start, stop):
        by = depth(at) - (start + stop) / 2
        start, stop = start + by, stop + by
    power, gains = e.links["power"].state.get("percent"), e.links["detector"].state.get("gain") or []
    follow = kind != "time"
    return {"kind": kind, "duration_s": float(a["duration_s"]), "start_um": start, "stop_um": stop, "step_um": float(z["step_um"]),
            "frames": int(z["frames"]), "repeats": int(z["repeats"]), "interval_s": float(z["interval_s"]),
            "depth_duration_s": float(z["depth_duration_s"]),
            "power": [float(v) for v in z["power_percent"]] if follow and z["power_on"] else None if power is None else [round(float(power), 2)] * 2,
            "gains": [[float(z["gain_percent"][0][k]), float(z["gain_percent"][1][k])] if follow and z["gain_on"]
                      else None if k >= len(gains) else [round(float(gains[k]), 1)] * 2 for k in range(len(e.cfg["detectors"]))]}


def settings_for(cfg: dict, r: dict) -> dict:
    """The configuration with what is recorded at one place. [start, stop] of power and gain differ: they follow the depth."""
    kind, order = KINDS[r["kind"]]
    z = {**cfg["zseries"], "start_um": r["start_um"], "stop_um": r["stop_um"], "step_um": r["step_um"], "frames": r["frames"], "order": order,
         "repeats": r["repeats"], "interval_s": r["interval_s"], "depth_duration_s": r["depth_duration_s"], "power_on": False, "gain_on": False}
    if kind != "time":
        if r["power"] and r["power"][0] != r["power"][1]:
            z.update(power_on=True, power_percent=list(r["power"]))
        if all(r["gains"]) and any(a != b for a, b in r["gains"]):
            z.update(gain_on=True, gain_percent=[[g[k] for g in r["gains"]] for k in (0, 1)])
    return {**cfg, "acquisition": {**cfg["acquisition"], "type": kind, "duration_s": r["duration_s"]}, "zseries": z}


@commands(name="tour", but=("complete", "plan", "poll"))
class Tour(StageJob):
    TITLE = "Recording at several locations"

    def __init__(self, engine):
        super().__init__(engine)
        self.places, self.rounds, self.notes = [], 1, ""
        self.number = 0  # of the place it is at, counted over all rounds, from 0
        self.info: dict | None = None  # of the recording that runs: see start_recording
        self.saved: dict[str, list] = {}  # name of the place -> files
        self.starting = False  # its own call of start_recording is not refused because of itself
        self._recording = False
        self.ending = False  # all recordings are made; power and gain go back
        self._failed = ""
        self._first_id = None
        self.drift = False  # the stage follows the tissue
        self._seen: dict = {}  # name of the place -> drift.Seen
        self.found: drift.Found | None = None  # at the present place
        self._looking = ""  # "": not yet at this place | live | done

    @property
    def total(self) -> int:
        return len(self.places) * self.rounds

    @property
    def place(self):
        return self.places[self.number % len(self.places)]

    # ------------------------------------------------------------------ before the start
    def complete(self) -> list:
        """All saved locations of this setup; those without settings of their own, such as the origin and places from Iris, get the present ones, not ticked."""
        for p in self.e.map.locations:
            if "kind" not in p.record:
                p.record = {"on": False, **present_settings(self.e, p.at)}
        return self.e.map.locations

    def opto_of(self, place, number: int, places) -> OptoPlan | None:
        """What is played there in this round; None: the plan of the Stimulation page."""
        own = stimulation(place.record, number)
        return OptoPlan() if own is None and any(p.record.get("opto") for p in places) else own

    def plan(self, place, places=()) -> tuple:
        """(scan, plan, errors) of one place, without the way to it. places: all that are recorded at."""
        e, r = self.e, place.record
        own = r.get("opto")
        scan, plan = e.plan(settings_for(e.cfg, r), self.opto_of(place, own["rounds"][0] if own else 1, places or [place]))
        errors = list(plan.errors)
        try:
            if r["power"]:
                if not 0 <= min(r["power"]) <= max(r["power"]) <= float(e.cfg["power"]["max_percent"]):
                    raise ValueError(f"Laser power: 0 to {float(e.cfg['power']['max_percent']):g} % are allowed.")
                e._check_light(max(r["power"]), z_um=None if plan.depths else depth(place.at))
            top = float(e.cfg["detector"]["max_percent"])
            if any(g and not 0 <= min(g) <= max(g) <= top for g in r["gains"]):
                raise ValueError(f"PMT gain: 0 to {top:g} % are allowed.")
            if r["kind"] != "time" and not all(r["gains"]) and any(g and g[0] != g[1] for g in r["gains"]):
                raise ValueError("A gain that follows the depth needs the gain of the other PMT, too.")
        except ValueError as error:
            errors.append(str(error))
        return scan, plan, errors

    # ------------------------------------------------------------------ start
    def start(self, places, rounds: int = 1, notes: str = "", follow: bool = False) -> None:
        """places: Location. follow: correct the drift of the tissue. Everything that can be known before is checked now, not at the third place."""
        e, places, rounds = self.e, list(places), int(rounds)
        e.mouse.check()
        e._require_idle()
        e._require_light()
        e._stage_free()
        e._need("scanner", "digitizer", *(["power"] if any(p.record["power"] for p in places) else []),
                *(["detector"] if any(any(p.record["gains"]) for p in places) else []))
        if not places:
            raise ValueError("No location is ticked.")
        if rounds < 1:
            raise ValueError("At least one round is needed.")
        e.check_channels()
        first = getattr(e.links["stage"].driver, "first_use", None)
        if first and first.most("um") is not None:
            raise ValueError(f"No tour yet. {first.why('um')}")
        if follow:
            if rounds < 2:
                raise ValueError("Drift is corrected from the second round on: enter at least two rounds, or untick it.")
            if e.finder.px_per_um is None:
                raise ValueError("It is not known yet how the image moves with the stage: press Calibrate at Find reference once.")
        now, need, places = e.position(), 0, copy.deepcopy(places)
        for p in places * min(rounds, 2):  # also the way from the last one back to the first
            try:
                for step in e.way_to(p.at, now):
                    now.update(step)
                scan, plan, errors = self.plan(p, places)
                errors += [w for w in [rounds_wrong(p, rounds)] if w]
                if errors:
                    raise ValueError(" ".join(errors))
                if follow:
                    around = drift.depths_around(e.cfg)
                    play = float(e.cfg["stage"]["backlash_um"])
                    for by in (around[0] - play, around[-1]):
                        e.links["stage"].driver.check({"z_fine": float(p.at.get("z_fine", now.get("z_fine", 0.0))) + by})
                e.check_depths(plan, now)
            except (ValueError, RuntimeError) as error:
                raise ValueError(f"{p.name}: {error}") from None
            need += e.bytes_of(scan, plan) * rounds
        e.check_space(need / min(rounds, 2))
        self.places, self.rounds, self.notes = places, rounds, notes
        self.number, self.saved, self.error, self._first_id = 0, {}, "", None
        self._cancel = threading.Event()
        self._job = {"stop": self._cancel}
        self.drift, self._seen, self.found = bool(follow), {}, None
        self._before, self.ending = e._settings_now(), False
        e._way = None
        e._msg(f"Recording at {len(places)} locations" + (f", {rounds} rounds" if rounds > 1 else "") + ": "
               + ", ".join(p.name for p in places) + (". The stage follows the tissue" if follow else ""))
        self._leave()

    def _words(self) -> str:
        r = f", round {self.number // len(self.places) + 1} of {self.rounds}" if self.rounds > 1 else ""
        return f"{self.place.name} ({self.number % len(self.places) + 1} of {len(self.places)}{r})"

    # ------------------------------------------------------------------ on the way
    def _leave(self) -> None:
        self.busy, self._recording, self._failed = f"Moving to {self._words()}", False, ""
        self._job, self._looking, self.found = {"stop": self._cancel}, "", None
        self._thread = threading.Thread(target=self._move, args=(self.place,), name="to the next location", daemon=True)
        self._thread.start()

    def _move(self, place) -> None:
        e = self.e
        try:
            target = {}
            for step in e.way_to(place.at, e.position()):
                self._wait(step)
                target.update(step)
            at = self._still(target) if target else {}
            end = time.monotonic() + 2  # until the position that is saved with the recording is this one
            while any(abs(e.position()[a] - at[a]) > 0.1 for a in target) and time.monotonic() < end:
                time.sleep(0.02)
            self._light(place.record["power"] and place.record["power"][0], [g and g[0] for g in place.record["gains"]], self._cancel)
        except Cancelled:
            e.halt_stage()
        except Exception as error:
            self._failed = str(error) or "the stage did not answer"

    # ------------------------------------------------------------------ drift
    def _look(self) -> None:
        """In live view, with the light of this place."""
        self.starting = True
        try:
            self.e.start_live()
        except Exception as error:
            self._end(f"{self.place.name}: {error}")
            return
        finally:
            self.starting = False
        first = self.place.name not in self._seen
        self.busy = f"{'Taking images to find' if first else 'Looking how far the tissue has moved at'} {self._words()}"
        self._job, self._looking = self.e.job, "live"
        self._thread = threading.Thread(target=self._follow, args=(self.place,), name="drift", daemon=True)
        self._thread.start()

    def _follow(self, place) -> None:
        e, frames = self.e, int(self.e.cfg["drift"]["frames"])
        try:
            if place.name not in self._seen:
                self._seen[place.name] = drift.look(self, e.position(), frames)
                self.found = drift.Found({a: 0.0 for a in ("x", "y", "z_fine")})
                return
            before = dict(place.at)
            found = self.found = drift.follow(self, self._seen[place.name], e.finder.px_per_um, frames)
            if not found.clear:
                if stimulation(place.record, self.number // len(self.places) + 1):
                    raise RuntimeError("the tissue was not recognised, so the stimulation cannot be aimed")
                e._msg(f"{place.name} was not recognised (similarity {found.score:.2f}): recorded where it was the last time", "WARN")
                return
            now = e.position()
            place.at.update({a: now[a] for a in ("x", "y", "z_fine")})  # of this series only: the saved location is another object
            place.record = deeper(place.record, place.at["z_fine"] - before["z_fine"])
            e._msg(f"{place.name}: the tissue has moved since the first round, the stage by {found.words()}")
        except Cancelled:
            e.halt_stage()
        except Exception as error:
            self._failed = str(error) or "no images came"

    def _light(self, power, gains, stop) -> None:
        """Laser power and gains, with the shutter closed. Until the devices say so: that is what is saved with the recording."""
        e = self.e
        pmt = e.links["detector"]
        if power is not None:
            e._set_power(float(power), stop)
        for k, g in enumerate(gains):
            if g is not None:
                pmt.do(lambda d, k=k, g=g: d.set_gain(k, float(g)), quiet=True).result(timeout=10)

        def there():
            now, has = e.links["power"].state.get("percent"), pmt.state.get("gain") or []
            return (power is None or (now is not None and abs(now - power) < 0.5)) and all(
                g is None or (k < len(has) and abs(has[k] - g) < 0.5) for k, g in enumerate(gains))
        end = time.monotonic() + 3
        while not there() and time.monotonic() < end and not stop.is_set():
            time.sleep(0.02)
        if not there() and not stop.is_set():
            raise RuntimeError("laser power or PMT gain did not reach their values")

    def _light_as_before(self) -> None:
        """In a thread: the devices may be slow."""
        b = self._before
        try:
            self._light(b["power"].get("percent"), b["detector"].get("gain") or [], self.e._closing)
        except Exception as error:
            self.e._msg(f"Laser power and gain are not back at their values from before: {str(error) or 'no answer'}", "ERROR")

    # ------------------------------------------------------------------ one after the other
    def poll(self) -> None:
        if not self.busy:
            return
        e = self.e
        if self._recording:
            if e.state == "idle":
                self._recorded(e.last_result or {})
        elif not self._thread.is_alive():
            if self.ending:
                self._ended()
            elif self._looking == "live":  # the light goes off before anything else
                self._looking = "done"
                e._stop_scan()
            elif self._cancel.is_set():
                self._end("Stopped.")
            elif self._failed:
                self._end(f"{'on the way to' if not self._looking else 'at'} {self.place.name}: {self._failed}")
            elif e.state == "idle":
                if self.drift and not self._looking:
                    self._look()
                else:
                    self._record()

    def _record(self) -> None:
        n = len(self.places)
        opto, found = self.opto_of(self.place, self.number // n + 1, self.places), self.found
        if opto is not None and found is not None:
            opto = shifted(opto, found.left_px)
        followed = {} if found is None else {"drift": {"moved_um": {a: round(v, 2) for a, v in found.moved.items()}, "left_px": [round(v, 2) for v in found.left_px],
                                                       "similarity": round(found.score, 3), "recognised": found.clear}}
        self.starting = True
        try:
            self.info = self.e.start_recording(self.notes, opto=opto, settings=settings_for(self.e.cfg, self.place.record), place={
                "name": self.place.name, "number": self.number % n + 1, "of": n, "round": self.number // n + 1, "of_rounds": self.rounds,
                "first_stack_id": self._first_id, "at": dict(self.place.at), **followed,
                "record": {k: v for k, v in self.place.record.items() if k != "on"}})
        except Exception as error:
            self._end(f"{self.place.name}: {error}")
            return
        finally:
            self.starting = False
        self._first_id = self.e.job["place"]["first_stack_id"]
        self.busy, self._recording = f"Recording at {self._words()}", True

    def _recorded(self, r: dict) -> None:
        self.saved.setdefault(self.place.name, []).extend(r.get("files", []))
        if self._cancel.is_set() or r.get("stopped"):
            self._end("Stopped.")
        elif r.get("frames", 0) < r.get("frames_planned", 1):  # what stopped it here would stop it at the next place, too
            self._end(f"the recording at {self.place.name} is not complete" + (f": {r['problems'][0]}" if r.get("problems") else ""))
        elif self.number + 1 < self.total:
            self.number += 1
            self._leave()
        else:
            self.number += 1
            self._end("")

    def _end(self, error: str) -> None:
        self.error, self._recording, self.ending = error, False, True
        if self.e._closing.is_set():
            self._ended()
            return
        self.busy = "Setting laser power and gain back"  # no other recording begins before that
        self._thread = threading.Thread(target=self._light_as_before, name="light as before", daemon=True)
        self._thread.start()

    def _ended(self) -> None:
        self.busy, self.ending, error = "", False, self.error
        done = f"{self.number} of {self.total} recordings"
        if error and error != "Stopped.":
            self.e._msg(f"Recording at several locations ended after {done}: {error}", "ERROR")
        else:
            self.e._msg(f"Recording at several locations {'stopped after ' if error else 'done, '}{done}")
