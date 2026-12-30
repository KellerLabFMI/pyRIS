"""The disk unit, the pulsed laser and its power on a setup with cameras. Each has a thread of its own (link.py), so a slow motor never holds up the images.

The laser is a light source with `laser: true` in the list of LEDs: its TTL line, if it has one, is played by the board like that of an LED (a Pockels cell,
an AOM or a fast shutter). In addition the shutter of the laser itself is open only while a run needs that light: it opens before the first image and closes
with the end, after an error, and when the program closes.

A run is refused while the disk stands, is out of its speed or its shutter is closed. A slow change during a recording is told and saved with it.
"""

from __future__ import annotations

import time

from .. import journal
from ... import drivers
from ..device import Driver
from ..guard import SWITCHED
from ..twophoton.devices import check_power, measured_nm, mw_at, shutter_words
from ..twophoton.link import Link
from . import match
from .device import PART_NAMES

KINDS = ("disk", "imaging_laser", "power")
NAMES = {"disk": "Spinning disk", "imaging_laser": "Imaging laser", "power": "Laser power"}
DISK_TOLD_S = 10  # a disk that is out of its speed during a recording is told so often at most
OPEN_S = 10.0  # for the shutter of the laser


def present(cfg: dict) -> tuple:
    return tuple(k for k in KINDS if cfg["hardware"].get(k, drivers.NONE) != drivers.NONE)


class Confocal:
    def __init__(self, engine):
        self.engine, self.cfg = engine, engine.cfg
        self.kinds = present(self.cfg)
        self.changes: list[tuple] = []  # (time, words) during a recording
        self._told = self._off_t = 0.0
        self.links = {k: self._link(k) for k in self.kinds}

    def _link(self, kind: str) -> Link:
        def connect():
            dev, _, found = drivers.connect(self.cfg, kind)
            drivers.apply(self.cfg, found)
            if kind in SWITCHED and (kind != "imaging_laser" or dev.has_shutter(self.cfg["imaging_laser"])):
                self.engine.guard.add(kind, self.engine._msg)
            return dev
        return Link(NAMES[kind], connect, lambda d: d.status(), {"disk": 1.0, "power": 0.2}.get(kind, 0.5))

    # ------------------------------------------------------------------ what they say
    def state(self, kind: str) -> dict:
        link = self.links.get(kind)
        return link.state if link is not None and link.connected else {}

    def device(self, kind: str) -> Driver | None:
        link = self.links.get(kind)
        return link.driver if link is not None else None

    def known(self, kind: str) -> dict:
        """The settings of a device, with the limits that it told itself."""
        d = self.device(kind)
        return self.cfg[kind] if d is None else d.d

    @property
    def wavelength_nm(self) -> float:
        return float(self.state("imaging_laser").get("wavelength_nm") or 0)

    def power_mw(self, percent: float) -> float | None:
        return mw_at(self.cfg["power"], percent, self.wavelength_nm) if self.cfg["power"]["mw_at_full"] else None

    def is_laser(self, led: int) -> bool:
        return bool(self.cfg["leds"][led].get("laser"))

    # ------------------------------------------------------------------ orders
    def _do(self, kind: str, words: str, f, key: str) -> None:
        self.links[kind].do(f, key)
        if self.engine.state == "recording":
            self.changes.append((time.time(), words))
        journal.write("INFO", words)

    def _not_recording(self, what: str) -> None:
        if self.engine.state == "recording":
            raise RuntimeError(f"{what} cannot be changed during a recording.")

    def _light_on(self) -> bool:
        """In a run, or switched on by hand on the Devices page."""
        return self.engine.state in ("live", "recording") or any((self.engine.board_static or {}).get("leds") or ())

    def _stands(self) -> bool:
        s = self.state("disk")
        return s.get("spinning") is False and s.get("in_beam") is not False

    def set_speed(self, rpm: float) -> None:
        self._not_recording("The speed of the disk")
        d = self.device("disk")
        if d is not None and (d.highest is None or not d.lowest <= rpm <= d.highest):  # said at once, not by the thread
            raise ValueError(f"{rpm:g} rpm is outside {d.lowest:g} to {d.highest or 0:g} rpm.")
        self._do("disk", f"Disk {rpm:g} rpm", lambda d: d.set_speed(rpm), "speed")

    def spin(self, on: bool) -> None:
        self._not_recording("The disk")
        if not on and self._light_on():
            raise RuntimeError("Light is on: a disk that stands in it can be damaged. Press Stop first.")
        self._do("disk", "Disk turns" if on else "Disk stops", lambda d: d.spin(on), "spin")

    def set_disk_shutter(self, is_open: bool) -> None:
        self._not_recording("The shutter of the disk unit")
        self._do("disk", f"Shutter of the disk unit {'opened' if is_open else 'closed'}", lambda d: d.set_shutter(is_open), "shutter")

    def set_in_beam(self, on: bool) -> None:
        self._not_recording("The disk")
        if on and self._light_on() and self.state("disk").get("spinning") is False:
            raise RuntimeError("Light is on, and the disk stands: it could be damaged. Press Stop first.")
        self._do("disk", f"Disk {'in' if on else 'out of'} the light path", lambda d: d.set_in_beam(on), "in beam")

    def set_part(self, name: str, position: int) -> None:
        self._not_recording(PART_NAMES[name])
        self._do("disk", f"{PART_NAMES[name]}: position {position}", lambda d: d.set_part(name, position), name)

    def set_wavelength(self, nm: float) -> None:
        self._not_recording("The wavelength")
        lo, hi = (float(self.known("imaging_laser")[k] or 0) for k in ("min_nm", "max_nm"))
        if not lo <= nm <= hi:
            raise ValueError(f"{nm:g} nm is outside {lo:g} to {hi:g} nm.")
        # the same % can be more light there, and on the way
        now = self.wavelength_nm
        lo, hi = sorted((now, nm))
        self._check_power(float(self.state("power").get("percent") or 0), [now, nm, *(v for v in measured_nm(self.cfg["power"]) if lo < v < hi)])
        self._do("imaging_laser", f"Wavelength {nm:g} nm", lambda d: d.set_wavelength(nm), "nm")

    def _check_power(self, percent: float, wavelengths) -> None:
        if "power" in self.kinds:
            for nm in wavelengths:
                check_power(self.cfg["power"], percent, nm)

    def set_power(self, percent: float) -> None:
        """Can be changed while it records; it is then saved with the recording."""
        most = float(self.cfg["power"]["max_percent"])
        if not 0 <= percent <= most:
            raise ValueError(f"Laser power {percent:g} % is outside 0 to {most:g} %.")
        self._check_power(percent, [self.wavelength_nm])
        self._do("power", f"Laser power {percent:g} %", lambda d: d.set_percent(percent), "power")

    # ------------------------------------------------------------------ the disk and the exposure
    @property
    def turning_rpm(self) -> float | None:
        """The speed that it has, or gets: None if there is no disk in the light path or it is not known."""
        s = self.state("disk")
        return None if not s or s.get("in_beam") is False else float(s.get("wanted") or 0) or None

    def scans(self, sched) -> float | None:
        per_turn, rpm = self.known("disk")["images_per_turn"] if "disk" in self.kinds else None, self.turning_rpm
        return match.scans(sched.light_s, rpm, float(per_turn)) if per_turn and rpm else None

    def fitting(self, sched) -> tuple[str, float] | None:
        """("rpm", speed) or, if the speed cannot be set to a fitting one, ("exposure", s). None: nothing to change, or not known."""
        n = self.scans(sched)
        if n is None or match.fits(n):
            return None
        d, per_turn = self.device("disk"), float(self.known("disk")["images_per_turn"])
        if d is not None and "speed" in d.can:
            rpm = match.fitting_rpm(sched.light_s, per_turn, d.lowest, d.highest)
            if rpm is not None:
                return "rpm", rpm
        return "exposure", match.fitting_exposure(sched.light_s, self.turning_rpm, per_turn)

    def tell(self, sched) -> None:
        """Adds to the warnings of a schedule."""
        n = self.scans(sched) if sched.ok else None
        if n is None or match.fits(n):
            return
        what = self.fitting(sched)
        fix = f"{what[1]:g} rpm fits" if what[0] == "rpm" else f"an exposure of {what[1] * 1e3:.3f} ms fits"
        if n < 1:
            text = f"The exposure is shorter than one scan of the disk ({n:.2f}): a part of the image stays dark"
        else:
            text = f"The disk scans the image {n:.2f} times in one exposure, which gives stripes of {100 * match.stripes(n):.1f} % of the brightness"
        sched.warnings.append(f"{text}; {fix}.")

    # ------------------------------------------------------------------ a run
    def _off_speed(self) -> str:
        s = self.state("disk")
        if s.get("rpm") is None or not s.get("wanted"):
            return ""
        off = abs(s["rpm"] / s["wanted"] - 1)
        return f"it has {s['rpm']:g} instead of {s['wanted']:g} rpm" if off > float(self.cfg["disk"]["tolerance_percent"]) / 100 else ""

    def require(self, leds) -> None:
        """Refuses a run that could not give good images, before anything is switched on."""
        lasers = [j for j in leds if self.is_laser(j)]
        for k in self.kinds:
            link = self.links[k]
            if not link.connected and (k == "disk" or lasers):
                raise RuntimeError(f"{NAMES[k]}: not connected{': ' + link.error if link.error else ''}. Check it on the Devices page.")
        s = self.state("disk")
        if s and s.get("in_beam") is not False:
            if self._stands():
                raise RuntimeError("The disk stands: light on one place of it can damage it, and only its pinholes would be seen. Press Disk stands to start it.")
            if why := self._off_speed():
                raise RuntimeError(f"The disk is not at its speed yet: {why}. Wait a moment, then start again.")
        if s and s.get("shutter") is False:
            raise RuntimeError("The shutter of the disk unit is closed. Open it, then start again.")
        if lasers and "imaging_laser" in self.kinds and not self.state("imaging_laser").get("ready"):
            raise RuntimeError(f"The imaging laser is not ready: {self.state('imaging_laser').get('text') or 'no answer'}.")
        if lasers and "power" in self.kinds:
            if not self.state("power").get("arrived", True):
                raise RuntimeError("The laser power is still being set. Wait a moment, then start again.")
            self._check_power(float(self.state("power").get("percent") or 0), [self.wavelength_nm])

    def open_light(self, leds) -> None:
        """The shutter of the laser, just before the first image; it may take a moment, and is waited for."""
        self.changes = []
        d = self.device("imaging_laser")
        if d is None or not any(self.is_laser(j) for j in leds) or self.state("imaging_laser").get("shutter") is None:
            return  # one without a shutter that pyRIS could open
        end = time.monotonic() + OPEN_S

        def opened(d):
            d.set_shutter(True)
            while not (s := d.status())["shutter"]:
                if time.monotonic() > end:
                    raise RuntimeError("it did not open")
                time.sleep(0.05)
            return s
        try:
            self.links["imaging_laser"].do(opened, quiet=True).result(timeout=OPEN_S + 2)
        except Exception as error:
            self.close_light()
            raise RuntimeError(f"The shutter of the imaging laser: {str(error) or 'no answer'}.") from None

    def close_light(self) -> None:
        link = self.links.get("imaging_laser")
        if link is not None and link.connected:
            link.do(lambda d: d.set_shutter(False), "shutter", first=True)

    def poll(self) -> None:
        for link in self.links.values():
            for error in link.take_errors():
                self.engine._msg(error, "ERROR")
            for text in link.take_alarms():
                self.engine.critical(f"{text} Look at it now.")
        job, now = self.engine.job, time.time()
        if self._stands() and self._light_on() and not (job or {}).get("stop_requested"):
            if now - self._off_t < 2:  # the board was told and has not confirmed it yet
                return
            self._off_t = now
            why = "the disk stands. The light was switched off, because it can damage a disk that stands"
            self.close_light()
            if job is not None:
                job["disk_problem"] = f"spinning disk: {why}"
                self.engine._msg(f"Spinning disk: {why}.", "ERROR")
                self.engine.stop()
            else:
                self.engine._msg(f"Spinning disk: {why}.", "ERROR")
                self.engine.set_static(leds=[False] * len(self.cfg["leds"]))
            return
        if job is None or job["kind"] != "record" or "disk" not in self.kinds or job.get("stop_requested") or now - self._told < DISK_TOLD_S:
            return
        why = "it does not answer" if not self.links["disk"].connected else "" if self.state("disk").get("in_beam") is False else self._off_speed()
        if why:
            self._told = now
            self.changes.append((now, f"disk: {why}"))
            job["disk_problem"] = f"spinning disk: {why}"  # with the result of the recording
            self.engine._msg(f"Spinning disk: {why}. The recording goes on; its images can have stripes.", "ERROR")

    # ------------------------------------------------------------------ for the files
    def at_start(self, sched) -> dict:
        out = {k: dict(self.state(k)) for k in self.kinds}
        out["scans_per_exposure"] = self.scans(sched)
        if "power" in out:
            out["power"]["mw_at_sample"] = self.power_mw(float(out["power"].get("percent") or 0))
        return out

    def for_wii(self, now: dict) -> dict:
        """Lines for the text file beside each movie."""
        disk, laser, power, out = now.get("disk") or {}, now.get("imaging_laser") or {}, now.get("power") or {}, {}
        if disk:
            out["Disk"] = self.links["disk"].label
            out["Disk_rpm"] = disk["rpm"] if disk.get("rpm") is not None else "not known"
            out["Disk_in_beam"] = {True: "yes", False: "no"}.get(disk.get("in_beam"), "not known")
            if now["scans_per_exposure"]:
                out["Disk_scans_per_exposure"] = f"{now['scans_per_exposure']:.3f}"
            out.update({f"Disk_{k}": v for k, v in (disk.get("parts") or {}).items()})
        if laser:
            out["Laser_nm"] = laser.get("wavelength_nm")
        if power:
            out["Laser_power_percent"] = power.get("percent")
            out["Laser_power_mW_at_sample"] = "not measured" if power.get("mw_at_sample") is None else f"{power['mw_at_sample']:.2f}"
        return out

    # ------------------------------------------------------------------ start and end of the program
    def reopen(self) -> bool:
        todo = [link for link in self.links.values() if not link.connected]
        for link in todo:
            link.reopen()
        return bool(todo)

    def startup_steps(self) -> list:
        return [(NAMES[k], lambda item, k=k: self._opened(k)) for k in self.kinds]

    def _opened(self, kind: str) -> str:
        link, e = self.links[kind], self.engine
        e._await(lambda: link.answered, e.READY_S, "It does not answer.")
        if not link.connected:
            raise RuntimeError(f"Not connected: {link.error}")
        if kind == "imaging_laser":
            link.do(lambda d: d.set_shutter(False), quiet=True).result(timeout=e.ANSWER_S)
            return f"{link.label}: " + ("shutter closed" if link.state.get("shutter") is not None else "pyRIS cannot close its shutter")
        return link.label + (": 0 %" if kind == "power" else "")

    def shutdown_steps(self) -> list:
        """The light first."""
        def close(kind):
            by_hand = kind == "imaging_laser" and shutter_words(self.state(kind)) == "by hand"
            if not self.links[kind].close():
                from ..shutdown import NotUsed
                raise NotUsed("Not connected")
            if by_hand:
                return "As it was: pyRIS cannot close its shutter. Close it by hand"
            return {"disk": "Shutter closed, disk stopped, as far as pyRIS can do it", "power": "0 %", "imaging_laser": "Shutter closed"}[kind]
        return [(NAMES[k], lambda item, k=k: close(k)) for k in ("imaging_laser", "power", "disk") if k in self.kinds]
