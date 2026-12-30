"""What can change from one frame to the next, as a table beside the recording: <recording>_framelog.csv in records_folder, one row for each saved
frame (storage.frame_details, off for the setups of the lab). A text file, because it grows while the recording runs: if the program is killed,
all rows up to the last half second are there.

The recording never waits for it. Who has the frames only leaves a small note about each (put). A thread of its own makes the rows and writes
them, twice a second. If that fails the recording goes on, and the reason is told at its end.

In the NWB file it is a table of intervals (add_table), with the times of the images there.
"""

from __future__ import annotations

import csv
import threading
from collections import deque
from pathlib import Path

import numpy as np

ENDING = "_framelog.csv"
AGE = "s from this reading to the end of the frame. The device is asked now and then, not for each frame"
COLUMNS = {  # name -> what it is. {}: the channel
    "frame": "Number of the image in its file, from 0. The layers of a volume follow each other",
    "layer": "Layer of the volume, from 1",
    "start_s": "Begin of the frame, s from the first one of the file, by the rate of the scanner or the clock of the board",
    "stop_s": "End of the frame, on the same clock. With averaging: the end of its last scan",
    "status": "ok, or blank: the frame was lost, and an image of zeros is in its place",
    "scans": "Scans of which the frame is the mean. Fewer than chosen if some were lost",
    "stage_x_um": "Position of the stage, read from its controller",
    "stage_y_um": "Position of the stage, read from its controller",
    "stage_z_fine_um": "Position of the stage, read from its controller",
    "stage_z_coarse_um": "Position of the stage, read from its controller",
    "stage_rotation_deg": "Position of the stage, read from its controller",
    "stage_age_s": AGE,
    "z_planned_um": "Depth of a z series, fine + coarse z, as planned",
    "piezo_v": "Voltage of the piezo for this layer, as set",
    "lens_plane_um": "This layer below the focus, set with the focus lens",
    "power_percent": "Power of the imaging laser, as set",
    "power_mw": "Power at the sample, calculated from the last measurement with the power meter",
    "power_arrived": "1: the power has reached what was set",
    "power_age_s": AGE,
    "laser_nm": "Wavelength, read from the imaging laser",
    "laser_shutter": "1: the shutter of the imaging laser is open, read from the laser",
    "laser_ready": "1: the imaging laser is warm and its mode locked, read from the laser",
    "laser_output_w": "Power that leaves the imaging laser, read from the laser",
    "laser_age_s": AGE,
    "pmt_age_s": AGE,
    "{}_gain_percent": "Gain of the PMT of this channel, as set",
    "{}_on": "1: the PMT of this channel is on, as last known",
    "{}_saturated_px": "Pixels of this channel at the highest value that the file can hold",
    "saturated_px": "Pixels at the highest value of the camera",
    "opto_ms": "Time in this frame that belongs to a pulse of the opto laser",
    "camera_counter": "Number that the camera gave the image",
    "camera_time_s": "Time that the camera gave the image, on its own clock",
    "arrival_s": "When the image had reached the computer, s from the start of the whole recording",
    "exposure_tick": "Begin of the exposure in samples of the board, for a camera that runs at its own rate",
    "{}_ms": "Time in this frame that belongs to a pulse of this stimulation",
}


def what(column: str) -> str:
    """What a column has, in words."""
    if column in COLUMNS:
        return COLUMNS[column]
    return next((text for name, text in COLUMNS.items() if name.startswith("{}") and column.endswith(name[2:])), "")


def as_text(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, (bool, np.bool_)):
        return str(int(v))
    return f"{v:.10g}" if isinstance(v, (float, np.floating)) else str(v)


def saturated(frame, full: int) -> int | None:
    """Pixels at this value. The largest number is found several times faster than they are counted, and mostly that is all.
    None: there was no memory to count them, which does not concern the frame itself."""
    try:
        return int(np.count_nonzero(frame == full)) if frame.max() >= full else 0
    except MemoryError:
        return None


class Share:
    """How long the light of a list of pulses is on within a frame. on, off: in any unit, pulses do not overlap."""

    def __init__(self, on, off):
        order = np.argsort(np.asarray(on, float), kind="stable")
        self.on, off = np.asarray(on, float)[order], np.asarray(off, float)[order]
        self.length = off - self.on
        self.before = np.concatenate(([0.0], np.cumsum(self.length)))

    def _until(self, t: float) -> float:
        k = int(np.searchsorted(self.on, t, side="right"))
        return 0.0 if k == 0 else float(self.before[k - 1] + min(t - self.on[k - 1], self.length[k - 1]))

    def within(self, a: float, b: float) -> float:
        return self._until(b) - self._until(a)


class FrameLog:
    """The table of one file. rows(notes) makes the rows of those notes, in the thread that writes them."""

    EVERY_S = 0.5
    WAIT_S = 5.0

    def __init__(self, path, columns, rows):
        self.path, self.columns, self.rows, self.error = Path(path), list(columns), rows, ""
        self._notes: deque = deque()
        self._end = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="frame details", daemon=True)
        self._thread.start()

    def put(self, note) -> None:
        self._notes.append(note)

    def close(self, wait: bool = True) -> str:
        """Writes the rest. Returns what went wrong. wait: until the file is closed."""
        self._end.set()
        if wait:
            self._thread.join(self.WAIT_S)
            if self._thread.is_alive():
                return f"{self.path.name} is not complete: the disk does not answer"
        return self.error and f"{self.path.name} is not complete: {self.error}"

    def _loop(self) -> None:
        try:
            with open(self.path, "x", encoding="utf-8", newline="") as f:
                f.write(",".join(self.columns) + "\n")
                ended = False
                while not ended:
                    ended = self._end.wait(self.EVERY_S)  # first, so that nothing is left behind
                    notes = [self._notes.popleft() for _ in range(len(self._notes))]
                    if notes:
                        f.write("".join(",".join(map(as_text, row)) + "\n" for row in self.rows(notes)))
                        f.flush()
        except Exception as error:
            self.error = str(error) or type(error).__name__
            self._notes = deque(maxlen=0)  # nothing piles up


def read(path) -> dict[str, list[str]]:
    """Column -> its texts. A last line that is not complete is left out."""
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    names, *rows = csv.reader(text[:text.rfind("\n") + 1].splitlines())
    rows = [r for r in rows if len(r) == len(names)]
    return {name: [r[k] for r in rows] for k, name in enumerate(names)}


def _numbers(texts: list[str]):
    try:
        return np.array([float(t) if t else np.nan for t in texts])
    except ValueError:
        return texts


def add_table(path, file, name: str, at=None, text: str = "") -> None:
    """The table as intervals of an open NWBFile. at: s of each image of the movie in it; None: as in the table. Raises ValueError if it cannot be read."""
    from pynwb.epoch import TimeIntervals
    columns = read(path)
    if missing := {"frame", "start_s", "stop_s"} - set(columns):
        raise ValueError(f"it has no {', '.join(sorted(missing))}")
    frame, start, stop = (_numbers(columns.pop(k)) for k in ("frame", "start_s", "stop_s"))
    if not all(isinstance(v, np.ndarray) for v in (frame, start, stop)):
        raise ValueError("its times are no numbers")
    frame, lasts = frame.astype(int), stop - start
    lasts = np.where(np.isfinite(lasts), lasts, np.median(lasts[np.isfinite(lasts)]) if np.isfinite(lasts).any() else 0.0)
    if at is not None and len(at):
        start = np.where(frame < len(at), np.asarray(at, float)[np.minimum(frame, len(at) - 1)], np.nan)
    good = np.flatnonzero(np.isfinite(start))
    if not len(good):
        return
    table = TimeIntervals(name=name, description="What can change from one image to the next, as it was when each was taken" + text)
    data = {"start_time": start, "stop_time": start + lasts, "frame": frame}
    for column, texts in columns.items():
        if any(texts):  # not one of a device that the setup does not have
            data[column] = _numbers(texts)
            table.add_column(name=column, description=what(column) or column)
    table.add_column(name="frame", description=what("frame"))
    for column, values in data.items():
        table[column].extend([values[i] for i in good])
    table.id.extend(range(len(good)))
    file.add_time_intervals(table)


def tables(build) -> None:
    """For combine.py: the table of each movie, with the times of its images there. One of a two-photon recording belongs to all channels, and has the times
    of the first."""
    files = build.files.originals
    names = {Path(name).stem[len(build.base):].strip("_"): name for kind in ("twophoton", "widefield") for name in build._movies if build._kinds[name] == kind}
    movies = {suffix: f"{build._kinds[name]}_" for suffix, name in names.items()}
    for name, path in build.at.items():
        if not name.endswith(ENDING):
            continue
        own = name[len(build.base):-len(ENDING)].strip("_")
        suffix = own if own in movies else next(iter(movies), None) if not own else None
        movie = None if suffix is None else build.file.acquisition.get((movies[suffix] + suffix).rstrip("_"))
        at, text = None, ""
        if movie is not None:
            text = f". The times are those of {movie.name}"
            images = files[names[suffix]].layout.rows
            at = np.asarray(getattr(movie.timestamps, "data", movie.timestamps)) if movie.timestamps is not None else movie.starting_time + np.arange(images) / movie.rate
        try:
            add_table(path, build.file, build._name(f"{movie.name if own and movie is not None else own or 'twophoton'}_frames"), at, text)
        except (OSError, ValueError) as error:
            build.files.problems.append(f"{name} is kept only as it is: {error}")
