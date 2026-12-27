"""The details of each frame of a two-photon recording (../framelog.py). The acquisition process tells which frames it has written and when they ended;
the devices say in between where they are (link.py). Here both come together: a frame gets the last reading before its end, and its age."""

from __future__ import annotations

from bisect import bisect_right

import numpy as np

from ..framelog import FrameLog, Share
from .devices import mw_at

STAGE = {"x": "stage_x_um", "y": "stage_y_um", "z_fine": "stage_z_fine_um", "z_coarse": "stage_z_coarse_um", "rotation": "stage_rotation_deg"}


class FrameDetails(FrameLog):
    def __init__(self, path, cfg, links, scan, plan, channels, numbers, first_round: int, no_light=lambda: ()):
        """channels, numbers: suffixes of the files, and which PMT each has. first_round: of the recording, with which this file begins.
        no_light: numbers of the pulses of which is known by now that they stayed dark (slm.py)."""
        self.cfg, self.links, self.scan, self.plan = cfg, links, scan, plan
        self.numbers, self.first_round = numbers, first_round
        self.first = None  # first scan of the file
        self.light, self.no_light, self._left_out = None if plan.pulses is None else self._share(), no_light, 0
        self.ends, at = [], 0
        for s in plan.segments:
            at += s.rounds
            self.ends.append(at)
        self._mw: dict = {}
        super().__init__(path, [
            "frame", "layer", "start_s", "stop_s", "status", "scans",
            *STAGE.values(), "stage_age_s", "z_planned_um", "piezo_v", "lens_plane_um",
            "power_percent", "power_mw", "power_arrived", "power_age_s",
            "laser_nm", "laser_shutter", "laser_ready", "laser_output_w", "laser_age_s",
            *(f"{c}_{what}" for c in channels for what in ("gain_percent", "on")), "pmt_age_s",
            *(f"{c}_saturated_px" for c in channels), "opto_ms"], self._rows)

    def _share(self, without=()) -> Share:
        p = self.plan.pulses
        on, off = (p.on, p.off) if p.visit is None else (p.visit.on / p.visit.per_line, p.visit.off / p.visit.per_line)  # to the pixel
        if without:
            on, off = np.delete(on, list(without)), np.delete(off, list(without))
        return Share(on, off)

    def _power_mw(self, percent, nm, second=False):
        if second:
            full = self.cfg["second_laser"]["mw_at_full"]
            return None if percent is None or full is None else percent / 100 * float(full)
        if percent is None or not nm:
            return None
        if (percent, nm) not in self._mw:
            if len(self._mw) > 1000:
                self._mw.clear()
            self._mw[percent, nm] = mw_at(self.cfg["power"], float(percent), float(nm), self.cfg.get("_power_curves"))
        return self._mw[percent, nm]

    def _opto_ms(self, scans):
        dark = sorted(self.no_light())
        if len(dark) != self._left_out:
            self.light, self._left_out = self._share(dark), len(dark)
        n = self.scan.swept_lines
        return 1000 * sum(self.light.within(s * n, (s + 1) * n) for s in scans) / self.plan.pulses.line_rate_hz

    def _rows(self, notes):
        said = {}
        for kind in ("stage", "power", "imaging_laser", "detector"):
            readings = self.links[kind].readings.copy() if kind in self.links else ()
            said[kind] = [r[0] for r in readings], readings
        scan, p = self.scan, self.scan.layers
        for n, i, end, made, blank, full in notes:
            now, age = {}, {}
            for kind, (times, readings) in said.items():
                k = bisect_right(times, end) - 1
                now[kind] = readings[k][1] if k >= 0 else {}
                age[kind] = round(end - times[k], 3) if now[kind] else None
            turn, layer = divmod(i, p)
            scans = range(turn * scan.frame_average * p + layer, self.ends_scan(turn, layer) + 1, p)
            self.first = scans[0] if self.first is None else self.first
            at, power, laser, pmt = now["stage"], now["power"], now["imaging_laser"], now["detector"]
            segment = self.plan.segments[min(bisect_right(self.ends, self.first_round + n // p), len(self.ends) - 1)]
            second = layer % scan.lasers > 0  # the frame of the laser that takes turns with the imaging laser (beam.py)
            percent = power.get("second" if second else "percent")
            if second:
                laser = {"wavelength_nm": self.cfg["second_laser"]["nm"]}  # pyRIS does not talk to it
            nm, gains, on = laser.get("wavelength_nm"), pmt.get("gain") or [], pmt.get("on") or []
            yield [n, layer + 1, round((scans[0] - self.first) / scan.scan_rate_hz, 6), round((scans[-1] + 1 - self.first) / scan.scan_rate_hz, 6),
                   "blank" if blank else "ok", made,
                   *(None if at.get(a) is None else round(float(at[a]), 3) for a in STAGE), age["stage"],
                   segment.z_um, float(scan.piezo_v[layer]) if layer < len(scan.piezo_v) and not scan.planes_um else None,
                   float(scan.planes_um[layer]) if scan.planes_um else None,
                   percent, self._power_mw(percent, nm, second), power.get("arrived"), age["power"],
                   nm, laser.get("shutter"), laser.get("ready"), laser.get("output_w"), age["imaging_laser"],
                   *(v for k in self.numbers for v in (gains[k] if k < len(gains) else None, on[k] if k < len(on) else None)), age["detector"],
                   *full, 0.0 if self.light is None else round(self._opto_ms(scans), 4)]

    def ends_scan(self, turn: int, layer: int) -> int:
        return ((turn + 1) * self.scan.frame_average - 1) * self.scan.layers + layer
