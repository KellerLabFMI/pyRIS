"""Lifetime imaging as the engine and the window see it (engine.flim; None on setups without a photon timing unit).

It measures along with every scan, live or recorded, and with a recording it writes <name>_photons.ptu beside the images. The unit is started before the
scanner, so that no line pulse is missed; if it does not answer in time, the images begin without it.
"""

from __future__ import annotations

import csv
import multiprocessing as mp
import queue
import time
from dataclasses import asdict

from ... import enforced, journal
from ...config import save_overrides
from ...savefile import write_text
from ...shutdown import NotUsed, end_process
from ..scan import line_shift
from .decay import Response, response_from, responses
from .device import boards_of
from .images import View
from .lens import ALL, Lens
from .worker import flim_worker

BYTES_PER_S = 40e6  # that are kept free on the disk: 10 million photons per second
LENS = ("lens_planes", "lens_range_um", "lens_phase", "lens_up")
SHOWN = ("seconds", "sine", *LENS)  # settings that change what is collected


class Flim:
    START_S = 1.5
    KEEP = 7200  # values of the time courses

    def __init__(self, engine):
        self.e, self.d = engine, engine.cfg["lifetime"]
        self.state: dict | None = None  # {"label"} or {"error"}; None: not known yet
        self.plane = ALL  # with a TAG lens: the one that is shown
        self.record = True  # photons of the next recordings are saved
        self.view: View | None = None
        self.count = 0  # of the views
        self.rates: dict = {}
        self.courses: list = []  # (time in s, detector, name of the ROI, photons, lifetime in ns)
        self._begun = 0.0
        self.run = None  # {"run", "path", "photons", "problem", "dark", "job"}
        self.finished: dict | None = None  # the last file
        self._closed: str | None = None
        ctx = mp.get_context("spawn")
        self.commands, self.status = ctx.Queue(), ctx.Queue()
        self.process = ctx.Process(target=flim_worker, name="pyris-photons", daemon=True, args=(engine.cfg, self.commands, self.status, engine.world))
        self.process.start()
        self.commands = journal.told(engine, "photon timing unit", self.commands, but=("show", "stop", "start"))

    # ------------------------------------------------------------------ settings
    @property
    def responses(self) -> list:
        """Of each detector; None: not calibrated."""
        return responses(self.d["calibration"], len(self.e.channels))

    def calibrate(self, k: int, response: Response) -> None:
        """Of one detector. Kept for the setup: it depends on the cables and the detector, not on the sample."""
        n = len(self.e.channels)
        kept = [dict(c or {}) for c in (list(self.d["calibration"]) + [{}] * n)[:n]]
        kept[k] = {"t0_ns": round(response.t0_ns, 4), "sigma_ns": round(response.sigma_ns, 4), "source": response.source, "made": time.strftime("%Y-%m-%d %H:%M")}
        self.d["calibration"] = kept
        self._save()
        self.e._msg(f"Lifetime calibration of {self.e.channels[k]}: the light of a pulse comes at {response.t0_ns:.2f} ns, spread {response.sigma_ns * 1000:.0f} ps ({response.source})")

    def calibrate_with(self, tau_ns: float) -> list:
        """With a dye whose lifetime is known, all over the image: every detector that sees enough of it. Returns them."""
        if self.view is None:
            raise RuntimeError("There are no photons yet: start the live view first.")
        view, done, most = self.view, [], 0.0
        for row, k in enumerate(view.detectors):
            phasor, n = view.phasor_of(row, 0)
            most = max(most, n)
            if n >= 10_000:
                self.calibrate(k, response_from(phasor, tau_ns, view.clock.omega))
                done.append(k)
        if not done:
            raise RuntimeError(f"{most:.0f} photons are too few for a calibration: at least 10,000 are needed.")
        return done

    def set(self, **values) -> None:
        """seconds, sine, tau_ns, least_photons, smooth, and those of a TAG lens."""
        changed = {k: v for k, v in values.items() if self.d[k] != v}
        enforced.allow(self.e.cfg, {"lifetime": changed})
        self.d.update(changed)
        if changed:
            self._save()
        if set(changed) & set(SHOWN):
            self.show_again()

    def _save(self) -> None:
        save_overrides(self.e.cfg, {"lifetime": self.d})

    def align(self) -> float:
        """Brings the two scan directions in line in the photon image. The unit gets the line pulse over another cable than the digitizer. Returns the change in µs."""
        if self.view is None or self.run is None:
            raise RuntimeError("Start the live view first.")
        plan = self.run["plan"]
        if plan.line_average > 1:
            raise RuntimeError("Each line is now the mean of both scan directions, so their offset cannot be seen. Set Line averaging to Off.")
        shift, sure = max((line_shift(a[plan.flyback_lines:], plan.flyback_lines) for a in self.view.counts), key=lambda x: x[1])
        if sure < 0.25:
            raise RuntimeError("The photon image shows too little to bring the lines in line. Go to bright cells, or average for longer.")
        d = self.e.cfg["digitizer"]
        by = shift / 2 * float(d["samples_per_pixel"]) / float(d["sample_rate_mhz"])
        self.d["shift_us"] = round(float(self.d["shift_us"]) + by, 5)
        self._save()
        self.show_again()
        return by

    # ------------------------------------------------------------------ depths with a TAG lens
    @property
    def lens(self) -> Lens | None:
        return Lens.of(self.d)

    def set_plane(self, plane: int) -> None:
        """ALL: all depths together."""
        self.plane = int(plane)
        self.show_again()

    def align_depths(self) -> float:
        """Finds where in its period the lens turns round, from the photons. Returns it, as part of a period."""
        if self.lens is None:
            raise RuntimeError("No marker input is set for a TAG lens.")
        if self.view is None or self.run is None:
            raise RuntimeError("Start the live view first.")
        found = self.view.info.get("turn")
        if isinstance(found, str) or found is None:
            raise RuntimeError(found or "There are too few photons yet.")
        phase, sure = found
        if sure < 0.3:
            raise RuntimeError("The images at different depths are too much alike to find where the lens turns round. Go to a place with cells at different depths, "
                               "check that the lens is on, or average for longer.")
        self.set(lens_phase=round(phase, 4))
        return phase

    # ------------------------------------------------------------------ scans
    def _show(self) -> dict:
        return {"seconds": float(self.d["seconds"]), "sine": bool(self.d["sine"]), "shift_us": float(self.d["shift_us"]), "layer": self.e.layer,
                "regions": list(self.e.regions), "lens": asdict(self.lens) if self.lens else None, "plane": self.plane}

    def show_again(self) -> None:
        """Other ROIs, another layer or other settings: collected anew from now on."""
        show = self._show()
        if self.run is not None and show != self.run["show"]:
            self.view, self.run["show"] = None, show
            self.commands.put(("show", show))

    def bytes_for(self, seconds: float) -> int:
        return int(BYTES_PER_S * seconds) * max(b + 1 for b in boards_of(self.e.cfg) if b is not None) if self.record and self.connected else 0

    @property
    def connected(self) -> bool:
        return bool(self.state and "label" in self.state) and self.process.is_alive()

    def begin(self, scan, job) -> None:
        """Before the scanner starts. Never fails: the images do not depend on it."""
        self.view, self.courses, self._begun = None, [], time.monotonic()
        if self.run is not None:  # its scan has ended without a word
            self.finish(None)
        if not self.connected:
            if job["kind"] == "record" and self.record:
                self._problem(job, "the photon timing unit is not connected, so no photons are saved")
            return
        path = details = None
        if job["kind"] == "record" and self.record:
            names = job["parts"][0]["names"]
            path = str(names["folder"] / f"{names['base']}_photons.ptu")
            d = self.e.cfg["digitizer"]
            details = {"stack_id": names["stack"], "base": names["base"], "pixels": scan.roi[2], "lines": scan.roi[3], "scan": scan.to_dict(),
                       "line_offset": int(self.e.cfg["acquisition"]["line_offset"]), "shift_us": float(self.d["shift_us"]),
                       "digitizer": {k: d[k] for k in ("start_delay", "samples_per_pixel", "sample_rate_mhz")},
                       **({"lens": asdict(self.lens)} if self.lens else {}), "channels": list(self.e.channels), "calibration": [dict(c or {}) for c in self.d["calibration"]], "segments": []}
        room = 8192 + 60 * len(job["plan"].segments) if path else 0
        self.run = {"run": job["run"], "path": path, "plan": scan, "job": job, "dark": 0, "ready": False, "problem": "", "show": self._show()}
        self.commands.put(("start", {"run": job["run"], "plan": scan, "path": path, "details": details, "room": room, "show": self.run["show"],
                                     "line_offset": self.e.cfg["acquisition"]["line_offset"]}))
        end = time.monotonic() + self.START_S
        while self.run is not None and not self.run["ready"]:
            if time.monotonic() > end or not self.process.is_alive():
                self.commands.put(("stop", None))  # later it would not know which line is the first one
                self._problem(job, "the photon timing unit did not start in time, so no photons are saved")
                self.run["given_up"] = True
                return
            self._read(0.02)

    def _problem(self, job, text: str) -> None:
        self.e._msg(f"Lifetime: {text}. The images go on.", "ERROR")
        if job is not None and job["kind"] == "record":
            job["errors"].append(text)

    def finish(self, job) -> None:
        """The scan has ended. The file gets the list of the frames that were saved, so that both can be compared frame by frame."""
        run = self.run
        if run is None or run.get("ending") or run.get("given_up"):
            self.run = None if run and run.get("given_up") else run
            return
        run["ending"] = True
        details = None
        if run["path"] and job is not None:
            details = {"dark_frames": run["dark"], "segments": self._segments(job), "notes": job["notes"], "mouse": job["session"].get("subject_id", "")}
        self.commands.put(("stop", details))

    @staticmethod
    def _segments(job) -> list:
        """[first frame as saved, frames, depth in µm] of the uninterrupted pieces; frames are counted from the first line of the scan without the dark ones."""
        scan, plan = job["scan"], job["plan"]
        if not plan.uses_z:
            return [[0, (job.get("ended") or {}).get("saved", 0), None]]
        return [[(last - s.rounds) * scan.layers, s.rounds * scan.layers, s.z_um] for s, last in zip(plan.segments, job["rounds_at"])]

    def wait(self, seconds: float = 20.0) -> None:
        end = time.monotonic() + seconds
        while self.run is not None and time.monotonic() < end and self.process.is_alive():
            self._read(0.02)

    # ------------------------------------------------------------------ messages
    def poll(self) -> None:
        self._read()
        if not self.process.is_alive() and "error" not in (self.state or {}):  # also while it opens the unit
            self.state = {"error": "its process has ended"}
            self._problem(self.run and self.run["job"], "the process of the photon timing unit has ended")
            self.run = None

    def _read(self, wait_s: float = 0.0) -> None:
        while True:
            try:
                kind, data = self.status.get(timeout=wait_s) if wait_s else self.status.get_nowait()
            except queue.Empty:
                return
            wait_s = 0.0
            self._handle(kind, data)

    def _handle(self, kind, data) -> None:
        run = self.run
        if kind == "opened":
            self.state = {k: v for k, v in data.items() if k != "device"}
        elif kind == "started" and run is not None and data == run["run"]:
            run["ready"] = True
        elif kind == "view" and run is not None:
            self.view, self.count = data, self.count + 1
            self._course(data)
        elif kind == "rates":
            self.rates = data
        elif kind == "warning":
            self.e._msg(f"Lifetime: {data}", "WARN")
        elif kind == "trouble":
            self.e._msg(f"Lifetime: {data}.", "WARN")
            if run is not None and run["job"]["kind"] == "record":
                run["job"]["errors"].append(data)
        elif kind == "show_failed":
            self.e._msg(f"The lifetime images stopped, the photons are still saved: {data}", "ERROR")
        elif kind == "failed":
            if run is not None and data["run"] in (None, run["run"]):
                self._problem(run["job"], data["error"])
                run["ready"], run["problem"] = True, data["error"]
                if data["over"]:  # else "done" follows, with what was saved
                    self.run = None
        elif kind == "done":
            if run is not None and data["run"] == run["run"]:
                self.run = None
            if data["path"]:
                self.finished = data
                self.e._msg(f"Saved the photons: {data['photons']:,} in {data['path']}" + (f", up to the problem: {data['problem']}" if data["problem"] else "")
                            + (f". {data['missed_lines']} line pulses were missing; their photons are at the right lines" if data["missed_lines"] else ""),
                            "WARN" if data["problem"] else "INFO")
        elif kind == "closed":
            self._closed = data

    # ------------------------------------------------------------------ time courses
    def _course(self, view: View) -> None:
        now, known = time.monotonic() - self._begun, self.responses
        from .decay import corrected, tau_of
        for row, k in enumerate(view.detectors):
            response = known[k]
            if response is None:
                continue
            for r, name in enumerate(view.names):
                z, n = view.phasor_of(row, r)
                self.courses.append((round(now, 2), k, name, int(n), float(tau_of(*corrected(z.real, z.imag, response, view.clock.omega), view.clock.omega))))
        del self.courses[:-self.KEEP]

    def save_courses(self, path) -> None:
        import io
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["time_s", "channel", "roi", f"photons_in_{self.d['seconds']:g}_s", "lifetime_ns"])
        w.writerows([t, self.e.channels[k], name, n, f"{tau:.4f}"] for t, k, name, n, tau in self.courses)
        write_text(path, out.getvalue())

    # ------------------------------------------------------------------ end
    def reopen(self) -> None:
        if self.state is not None and "error" in self.state and self.process.is_alive():
            self.state = None
            self.commands.put(("open",))

    def shutdown(self, item=None) -> str:
        used = self.state is not None and "label" in self.state
        self.commands.put(("quit",))
        if not end_process(self.process, 30, self._read):
            raise RuntimeError("Its process did not answer and was ended.")
        self._read()
        if self._closed:
            raise RuntimeError(self._closed)
        if not used:
            raise NotUsed("Not connected")
        return "Measurement stopped, connection closed"
