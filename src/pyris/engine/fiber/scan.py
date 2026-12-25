"""Fiber scan: find the galvo voltages that put the laser on each fiber.

From FiberQuest. The camera cannot see the blue laser spot (the emission filter
blocks it), but a fiber glows when the laser hits it (autofluorescence). So the
mirrors are stepped over a square grid and, at every grid point, the mean of
each fiber ROI is read from the camera. That gives one map per fiber, and the
place of the bright blob in the map is the galvo voltage of that fiber.

1. Coarse grid over the whole square.
2. For every fiber found, a finer grid around its coarse position.
3. With three or more fibers that are not on one line: fit the straight
   (affine) relation between galvo volts and sensor pixels, from the fiber
   voltages and the ROI centres. This lets the laser be aimed at any pixel.

The board plays the grid on the clock of the camera triggers, one frame for
each grid point (engine.py); here is only what follows from the ROI means.
"""

from __future__ import annotations

import time

import numpy as np

# A fiber counts as found if its blob stands out from the rest of its map by
# at least this many times the scatter of the map.
MIN_CONTRAST = 5.0


# --- arithmetic, usable without any hardware ---------------------------------


def grid_values(centre, half_width, points):
    """Evenly spaced voltages from centre - half_width to centre + half_width."""
    return np.linspace(centre - half_width, centre + half_width, int(points))


def find_peak(x_values, y_values, fiber_map, baseline=None):
    """Find the bright blob in the map of one fiber.

    fiber_map[row, column] is the ROI mean with the mirrors at
    (x_values[column], y_values[row]). Returns a dictionary:
    found, x_v, y_v (centre of the blob), contrast, baseline, amplitude and
    half_width_v (how far the blob reaches from its centre).

    A fiber is wider than the laser spot, so the blob is a flat disc and its
    highest point is anywhere on it. The centre is therefore taken as the
    middle of all points above half the height.
    """
    fiber_map = np.asarray(fiber_map, dtype=float)
    valid = np.isfinite(fiber_map)
    if not valid.any():
        return {"found": False, "contrast": 0.0}
    values = fiber_map[valid]
    if baseline is None:
        baseline = float(np.median(values))  # most grid points miss the fiber
    scatter = 1.4826 * float(np.median(np.abs(values - np.median(values))))
    amplitude = float(values.max() - baseline)
    contrast = amplitude / max(scatter, 1e-9)

    # The blob: the brightest point and every point connected to it that is above
    # half the height. Bright points elsewhere in the map (the fiber signal also
    # changes by itself while the scan runs) do not belong to it.
    above = np.where(valid, fiber_map - baseline, 0.0)
    weights = np.zeros_like(above)
    if amplitude > 0:
        blob = _connected_region(above >= 0.5 * amplitude, np.unravel_index(np.argmax(above), above.shape))
        # Points next to the blob are on its edge: they count by how bright they are.
        edge = _grown_by_one(blob) & ~blob
        weights[blob] = 1.0
        weights[edge] = np.clip(above[edge] / (0.5 * amplitude), 0.0, 1.0)
    result = {
        "found": bool(amplitude > 0 and contrast >= MIN_CONTRAST),
        "contrast": float(min(contrast, 1e6)),
        "baseline": baseline,
        "amplitude": amplitude,
    }
    if amplitude <= 0 or weights.sum() <= 0:
        result["found"] = False
        return result
    grid_x, grid_y = np.meshgrid(x_values, y_values)
    x_v = float((weights * grid_x).sum() / weights.sum())
    y_v = float((weights * grid_y).sum() / weights.sum())
    lit = weights > 0
    reach = max(
        float(np.abs(grid_x[lit] - x_v).max()), float(np.abs(grid_y[lit] - y_v).max())
    )
    result.update(x_v=x_v, y_v=y_v, half_width_v=reach)
    return result


def _grown_by_one(region):
    """The region plus the points directly left, right, above and below it."""
    grown = region.copy()
    grown[1:, :] |= region[:-1, :]
    grown[:-1, :] |= region[1:, :]
    grown[:, 1:] |= region[:, :-1]
    grown[:, :-1] |= region[:, 1:]
    return grown


def _connected_region(allowed, start):
    """All points of `allowed` that can be reached from `start` in steps to a neighbour."""
    region = np.zeros_like(allowed, dtype=bool)
    region[start] = True
    while True:
        grown = _grown_by_one(region) & allowed
        if grown.sum() == region.sum():
            return region
        region = grown


def fit_affine(source_points, target_points):
    """Fit target = matrix * [source x, source y, 1] by least squares.

    Returns (matrix as a 2 x 3 array, rms error in target units), or
    (None, None) if there are fewer than 3 points or they lie on one line.
    """
    source = np.asarray(source_points, dtype=float)
    target = np.asarray(target_points, dtype=float)
    if len(source) < 3:
        return None, None
    design = np.column_stack([source, np.ones(len(source))])
    if np.linalg.matrix_rank(design, tol=1e-6 * max(np.abs(design).max(), 1.0)) < 3:
        return None, None  # all points on one line
    solution, _residuals, _rank, _singular = np.linalg.lstsq(design, target, rcond=None)
    matrix = solution.T
    error = design @ solution - target
    rms = float(np.sqrt((error**2).sum(axis=1).mean()))
    return matrix, rms


def apply_affine(matrix, points):
    """Apply a 2 x 3 matrix from fit_affine to points (n, 2)."""
    points = np.atleast_2d(np.asarray(points, dtype=float))
    return points @ np.asarray(matrix)[:, :2].T + np.asarray(matrix)[:, 2]


# --- the scan -----------------------------------------------------------------


def serpentine(x_values, y_values):
    """(row, column) of every grid point, row by row, back and forth so the mirrors only make small steps."""
    n = len(x_values)
    return [(row, column if row % 2 == 0 else n - 1 - column) for row in range(len(y_values)) for column in range(n)]


class FiberScan:
    """The grids to play and what came out of them.

    next_volts() gives the grid points of the next run, None after the last one;
    add(first, means) takes the ROI means of its frames as they arrive;
    result fills while the scan runs.
    """

    def __init__(self, rois, region, settings, limit_v):
        """region: (x, y, binning) of the camera, so that ROI centres can be given in sensor pixels."""
        self.settings, self.limit = settings, float(limit_v)
        half, n = float(settings["half_width_v"]), int(settings["points"])
        x_values, y_values = (grid_values(float(c), half, n) for c in settings["centre_v"])
        if max(np.abs(x_values).max(), np.abs(y_values).max()) > self.limit:
            raise ValueError(f"The fiber scan goes outside the galvo limits (±{self.limit:g} V).")
        x0, y0, binning = region
        self.fibers = [{"number": r.number, "name": r.name, "color": r.color, "found": False, "sensor_x": float(x0 + r.x * binning),
                        "sensor_y": float(y0 + r.y * binning), "sensor_radius": float(r.radius * binning)} for r in rois]
        self.maps = np.full((len(rois), n, n), np.nan)
        self.result = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "x_values": x_values, "y_values": y_values, "maps": self.maps,
                       "fibers": self.fibers, "volts_to_sensor": None, "sensor_to_volts": None, "fit_error_px": None,
                       "message": "", "finished": False}
        self.phase, self.done, self.total = "coarse scan", 0, n * n
        self._peaks = []
        self._grids = None  # of the run that plays: [(map (fibers, rows, columns), x_values, y_values, fiber)]
        self._cells = []  # for each point of the run: (map, row, column)

    def next_volts(self):
        """Grid points (n, 2) of the next run, or None."""
        if self._grids is None:
            self._grids = [(self.maps, self.result["x_values"], self.result["y_values"], None)]
        elif self.phase == "coarse scan":
            self._find_coarse()
            self.phase = "fine scan"
            self._grids = self._fine_grids()
        else:
            self._find_fine()
            self._grids = []
        self._cells = [(maps, row, column) for maps, xs, ys, _ in self._grids for row, column in serpentine(xs, ys)]
        if not self._cells:
            return None
        if self.phase == "fine scan":
            self.total += len(self._cells)
        return np.array([(xs[column], ys[row]) for _, xs, ys, _ in self._grids for row, column in serpentine(xs, ys)])

    def add(self, first, means):
        """ROI means (n, fibers) of the frames from grid point number `first` on. Frames from before are left out."""
        for i, row in enumerate(means, start=int(first)):
            if 0 <= i < len(self._cells):
                maps, r, c = self._cells[i]
                maps[:, r, c] = row
                self.done += 1

    def _find_coarse(self):
        xs, ys = self.result["x_values"], self.result["y_values"]
        self._peaks = [find_peak(xs, ys, m) for m in self.maps]
        for fiber, peak in zip(self.fibers, self._peaks):
            fiber.update(found=peak["found"], contrast=peak["contrast"])
            if peak["found"]:
                fiber.update(x_v=peak["x_v"], y_v=peak["y_v"])

    def _fine_grids(self):
        n, xs = int(self.settings["fine_points"]), self.result["x_values"]
        step = float(xs[1] - xs[0]) if len(xs) > 1 else 0.0
        if n < 3:
            return []
        out = []
        for i, peak in enumerate(self._peaks):
            if peak["found"]:
                half = peak["half_width_v"] + step
                grid = [np.clip(grid_values(peak[k], half, n), -self.limit, self.limit) for k in ("x_v", "y_v")]
                out.append((np.full((len(self.fibers), n, n), np.nan), *grid, i))
        return out

    def _find_fine(self):
        for maps, xs, ys, i in self._grids:
            peak = find_peak(xs, ys, maps[i], baseline=self._peaks[i]["baseline"])
            if "x_v" in peak:
                self.fibers[i].update(x_v=peak["x_v"], y_v=peak["y_v"])
            self.fibers[i]["fine"] = {"x_values": xs, "y_values": ys, "map": maps[i]}

    def finish(self, stopped=""):
        """The fit, and the summary in words. stopped: why it ended early; what was found until then is kept."""
        if stopped and self.phase == "coarse scan" and not self._peaks:
            self._find_coarse()
        result, used = self.result, [f for f in self.fibers if f["found"]]
        volts, pixels = [(f["x_v"], f["y_v"]) for f in used], [(f["sensor_x"], f["sensor_y"]) for f in used]
        to_sensor, error_px = fit_affine(volts, pixels)
        to_volts, _ = fit_affine(pixels, volts)
        fitted = to_sensor is not None and to_volts is not None
        if fitted:
            result.update(volts_to_sensor=to_sensor, sensor_to_volts=to_volts, fit_error_px=error_px)
        missing = [f["name"] for f in self.fibers if not f["found"]]
        parts = [f"stopped early: {stopped}"] if stopped else []
        parts.append(f"{len(used)} of {len(self.fibers)} fibers found")
        if missing:
            parts.append("not found: " + ", ".join(missing))
        parts.append(f"volts-to-pixels fit error {error_px:.1f} px" if fitted
                     else "no volts-to-pixels fit (needs 3 fibers that are not on one line)")
        result.update(message="; ".join(parts), finished=not stopped)
        self.phase = "stopped" if stopped else "done"
        return result


def moved(result, rois, region):
    """Names of the fibers whose ROI is not where it was during the scan, or that are new: their voltage does not hold."""
    x0, y0, binning = region
    was = {f["number"]: f for f in result["fibers"]}
    return [r.name for r in rois if r.number not in was or np.hypot(
        x0 + r.x * binning - was[r.number]["sensor_x"], y0 + r.y * binning - was[r.number]["sensor_y"]) > 0.5 * r.radius * binning]


def result_for_config(result):
    """The scan result as {name: value}, for the group "galvo_calibration" of the _config.h5.

    Per fiber there is one entry in each of fiber_number, fiber_name, fiber_found,
    x_v and y_v (NaN where the fiber was not found). The two fits are 2 x 3 matrices.
    """
    if result is None:
        return {}
    fibers = result["fibers"]
    values = {
        "time": result["time"],
        "summary": result["message"],
        "fiber_number": [int(fiber["number"]) for fiber in fibers],
        "fiber_name": [str(fiber["name"]) for fiber in fibers],
        "fiber_found": [bool(fiber["found"]) for fiber in fibers],
        "x_v": [float(fiber["x_v"]) if fiber["found"] else float("nan") for fiber in fibers],
        "y_v": [float(fiber["y_v"]) if fiber["found"] else float("nan") for fiber in fibers],
    }
    for name in ("volts_to_sensor", "sensor_to_volts"):
        if result[name] is not None:
            values[name] = np.asarray(result[name], dtype=float)
    if result["fit_error_px"] is not None:
        values["fit_error_px"] = float(result["fit_error_px"])
    return values
