"""The numbers for a FRET ratio (fret.py), measured in the live view that runs: what the PMTs give in the dark, and how much light of each molecule the
other channel sees. Mean images of frames as they are scanned, not those of the screen, which are rounded down."""

from __future__ import annotations

import time

from ..config import save_overrides
from . import fret
from .stagejob import Cancelled, StageJob

FRAMES = 60
CLOSED_S = 5.0  # the shutter of the laser has to say so within this time
WORDS = {"zero": "Measuring the zero of the PMTs", "leak": "Measuring the light of the donor in the acceptor channel",
         "back": "Measuring the light of the acceptor in the donor channel", "direct": "Measuring the acceptor with both lasers"}


class FretCalibration(StageJob):
    TITLE = "Calibrating FRET"

    def __init__(self, engine):
        super().__init__(engine)
        self.said = ""  # the result of the last measurement

    @property
    def d(self) -> dict:
        return self.e.cfg["fret"]

    @property
    def has_shutter(self) -> bool:
        """pyRIS can close the shutter of the imaging laser, and the laser says whether it is closed."""
        link = self.e.links["imaging_laser"]
        return link.driver.has_shutter(self.e.cfg["imaging_laser"]) and link.state.get("shutter") is not None

    def now(self) -> tuple[list, float]:
        """(gain of each PMT, wavelength)."""
        return [float(g) for g in self.e.links["detector"].state.get("gain") or []], self.e.wavelength_nm

    @property
    def two_lasers(self) -> bool:
        job = self.e.job
        return bool(job) and job["scan"].lasers > 1

    def powers(self) -> list | None:
        """% of both lasers, if they take turns."""
        p = self.e.links["power"].state
        return [float(p.get("percent") or 0), float(p.get("second") or 0)] if self.two_lasers else None

    def numbers(self):
        """As fret.numbers, for the settings of now. On the screen are the images of one laser at a time, so without what needs both."""
        return fret.numbers(self.d, *self.now())

    def measure(self, what: str, blocked: bool = False) -> None:
        """what: zero, leak, back or direct. blocked: the user has shut the light of the laser off by hand. Returns at once; then `busy`, and `said` or `error`."""
        e = self.e
        e._not_finding()
        e._not_calibrating()
        if e.state != "live" or e.job is None or e.job.get("stopped") or e.job["scan"].zoom != 1:
            raise RuntimeError("Start the live view first.")
        if e.job.get("pulses") is not None:
            raise RuntimeError("Not while the opto laser gives pulses.")
        on = e.links["detector"].state.get("on") or []
        if not on or not all(on):
            raise RuntimeError("Switch on the PMTs first, with the gains that you will record with.")
        if e.on_the_way:
            raise RuntimeError("The focus still moves: wait until it has arrived.")
        donor, acceptor = fret.channels(self.d, len(e.channels))
        if what == "direct" and (not self.two_lasers or min(self.powers()) <= 0):
            raise RuntimeError("Start the live view with two lasers in turn first, both with the power that you will record with.")
        if what == "zero":
            if not blocked and not self.has_shutter:
                raise RuntimeError("pyRIS cannot close the shutter of this laser: close it by hand first.")
        elif wrong := fret.fits(self.d["zero"], self.now()[0]):
            raise RuntimeError(f"Measure the zero first: it was {wrong}.")
        self.said = ""
        self._start(WORDS[what], self._measure, what, blocked, donor, acceptor)

    def _measure(self, what, blocked, donor, acceptor) -> None:
        before, powers = self.now(), self.powers()
        images = self._dark(blocked) if what == "zero" else self._mean()
        second = self._mean(1)[acceptor] if what == "direct" else None
        if self.now() != before or self.powers() != powers:
            raise RuntimeError("the gain, the wavelength or the laser power was changed meanwhile. Measure again.")
        names = self.e.channels
        if what == "zero":
            value = [round(float(m.mean()), 2) for m in images]
            self.said = "Zero of " + ", ".join(f"{n}: {v:g}" for n, v in zip(names, value)) + " counts"
        elif what == "direct":
            value, error = fret.share_excited(images[acceptor], second, self.d["zero"]["value"][acceptor])
            value = round(value, 4)
            self.said = f"The imaging laser excites the acceptor {100 * value:.1f} ± {100 * error:.1f} % as much as the second laser"
        else:
            own, other = (donor, acceptor) if what == "leak" else (acceptor, donor)
            zero = self.d["zero"]["value"]
            value, error = fret.bleed(images[own], images[other], zero[own], zero[other])
            value = round(value, 4)
            self.said = f"{names[other]} sees {100 * value:.1f} ± {100 * error:.1f} % of the light in {names[own]}"
        self.d[what] = {**fret.as_measured(value, *before), "made": time.strftime("%Y-%m-%d %H:%M"),
                        **({} if what == "zero" else {"donor": donor, "acceptor": acceptor}), **({"powers": powers} if what == "direct" else {})}
        self.save()
        self.e._msg(f"FRET: {self.said}")

    def save(self) -> None:
        save_overrides(self.e.cfg, {"fret": self.d})

    def _mean(self, laser: int = 0):
        """[channel][line, pixel], without the flyback. laser: 1 for the frames of the second one, at the depth that is on screen."""
        scan = self._job["scan"]
        return self._grab_halves(FRAMES, self.e.layer // scan.lasers * scan.lasers + laser).mean(axis=0)[:, scan.flyback_lines:]

    def _shut(self) -> bool:
        is_open = self.e.links["imaging_laser"].state.get("shutter")
        return is_open is not None and not is_open

    def _dark(self, blocked):
        e = self.e
        if blocked:
            return self._mean()
        was_open = bool(e.links["imaging_laser"].state.get("shutter"))
        e.set_laser_shutter(False)
        try:
            end = time.monotonic() + CLOSED_S
            while not self._shut():
                if self._cancelled():
                    raise Cancelled
                if time.monotonic() > end:
                    raise RuntimeError("the laser does not say that its shutter is closed.")
                time.sleep(0.02)
            time.sleep(0.5)  # a shutter in the beam does not say when it has arrived
            images = self._mean()
            if not self._shut():
                raise RuntimeError("the shutter of the laser was opened meanwhile. Measure again.")
            return images
        finally:
            if was_open and not self._cancelled():  # after Stop it stays closed
                e.set_laser_shutter(True)

    def _halt(self) -> None:
        """Nothing was moved from here."""
