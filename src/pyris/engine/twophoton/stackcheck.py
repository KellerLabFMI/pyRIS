"""Is a z series in order? The data viewer asks this whenever one is opened, and the 3D reconstruction before it reads the images. Only some frames of every
depth are looked at, so that it takes seconds; the files are only read.

  movement   the image goes to one side with z if the axis of the stage is not exactly that of the light, and jumps if the animal or the stage moves;
             the animal also moves while a depth is recorded
  in z       some frames of a depth show the one before or after it: the stage has not arrived yet, or the brain moves up and down
  depths     without light, or with nearly the same image as the one before

The movement is taken out wherever the series is shown. For the 3D images, frames are used at the depth that they show, and depths without light are left
out. The rest can only be said (words()).

An even movement is taken out only if all parts of the field show it: a tilted axis moves everything alike, dendrites that run obliquely do not.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

from .zlayout import Layout

SMALL, SMALL_PX = (0.5, 0.3), (2.0, 1.0)  # µm, or pixels: through the whole stack and from one depth to the next. Less is left as it is: it cannot be measured better


@dataclass(frozen=True)
class Found:
    """Of one stack. Depths have their numbers in the recording, from 0. Distances are (lines, pixels)."""

    shifts: tuple  # for each depth: by which it has to be moved, 0 in the middle of the stack
    even: tuple = (0.0, 0.0)  # from each depth to the next, as measured
    even_out: bool = False  # it is part of the shifts
    jump: float = 0.0  # largest one from a depth to the next, µm, or pixels if their size is not known
    unseen: float = 0.0  # smaller jumps cannot be told from noise, as jump. 0: not known, the field is too small
    unclear: tuple = ()  # depths that cannot be compared with the one before
    within: float | None = None  # movement during a depth, as jump: 9 of 10 parts of a second stay below it
    during: tuple = ()  # for each depth ((frame of it, lines, pixels), ...): by which the frames then have to be moved beside that; () if they lie still
    elsewhere: tuple = ()  # (depth, first frame of it, the one after the last, depth that these frames show)
    dark: tuple = ()
    same: tuple = ()  # with nearly the image of the one before
    lost: int = 0  # frames

    @property
    def moves(self) -> bool:
        return bool(np.any(self.shifts))

    def without_even(self) -> np.ndarray:
        """The shifts, if what goes on evenly has to stay."""
        out = np.array(self.shifts, float)
        if self.even_out:
            out -= np.arange(len(out))[:, None] * np.array(self.even)
        return out - np.median(out, axis=0)


# ---------------------------------------------------------------------- what is said
def _list(numbers) -> str:
    """'3, 5 to 9 and 12', counted from 1."""
    runs = []
    for d in sorted(numbers):
        if runs and runs[-1][1] == d - 1:
            runs[-1][1] = d
        else:
            runs.append([d, d])
    parts = [f"{a + 1}" if a == b else f"{a + 1} to {b + 1}" if b > a + 1 else f"{a + 1} and {b + 1}" for a, b in runs]
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _depths(numbers) -> str:
    return f"depth{'s' * (len(numbers) > 1)} {_list(numbers)}"


def words(found: Found, layout: Layout, corrected: bool = True) -> tuple[str, str]:
    """(kind of the status, what was found and done). corrected: the images are shown so."""
    um = np.array(layout.um_per_px[::-1], float)
    known, count = um.min() > 0 and layout.step_um > 0, len(layout.z_um)
    unit = "µm" if known else "pixels"
    slope = float(np.hypot(*(np.array(found.even) * um))) / layout.step_um if known else float(np.hypot(*found.even))
    how = f"{slope:.2f} µm to one side with every µm in z ({np.degrees(np.arctan(slope)):.0f}°)" if known else f"{slope:.2f} pixels to one side with every depth"
    done, wrong = [], []
    if found.moves:
        if found.even_out and slope * (layout.step_um if known else 1.0) * count > (SMALL if known else SMALL_PX)[0]:
            done.append(f"moved by {how}")
        if found.jump > (SMALL if known else SMALL_PX)[1] or not done:
            done.append(f"jumped by up to {found.jump:.1f} {unit} between two depths")
    if moving := [d for d, way in enumerate(found.during) if way]:
        done.append(f"moved during the depths, mostly by less than {found.within:.1f} {unit}" if len(moving) > count / 2 else f"moved during {_depths(moving)}")
    if len(found.unclear) > count / 4:
        wrong.append(f"how the image moves with z cannot be measured at {len(found.unclear)} of {count} depths, so they may be out of line")
    elif found.unseen > (1.0 if known else 3.0):
        wrong.append(f"the images are so dim that a jump of less than {found.unseen:.1f} {unit} between two depths cannot be seen")
    if not found.even_out and slope * (layout.step_um if known else 1.0) * count > (1.0 if known else 3.0):
        wrong.append(f"the image moves by {how}, but not alike in all parts of the field. It may be dendrites that run obliquely, so this was left")
    if found.dark:
        wrong.append(f"hardly any light at {_depths(found.dark)}")
    if found.same:
        wrong.append(f"{_depths(found.same)} show{'s' * (len(found.same) == 1)} nearly the same image as the one before")
    if found.lost:
        wrong.append(f"{found.lost} frames were lost")
    text = [f"z series checked, {count} depths."]
    if done:
        text.append(f"{'Corrected' if corrected else 'Not corrected'}: the image {' and '.join([', '.join(done[:-1]), done[-1]] if len(done) > 1 else done)}.")
    elif not wrong:
        text.append("The depths lie in line.")
    part = sum(b - a for _, a, b, _ in found.elsewhere) / (layout.frames * count)
    if part:
        text.append(f"In 3D, {max(1, round(100 * part))} % of the frames, from {_depths({d for d, *_ in found.elsewhere})}, are used at the depth beside it, which they show: the brain "
                    "or the stage moved in z.")
    if wrong:
        text.append(f"Look at it: {'; '.join(wrong)}.")
    return "warning" if wrong or part > 0.1 else "ok", " ".join(text)


# ---------------------------------------------------------------------- for the data viewer
def moved(layout: Layout, n: int, found: dict) -> np.ndarray:
    """[frame, (lines, pixels)]: by how much each of the n frames of a file is moved. found: of the stacks that were looked at; of the others only what goes
    on evenly is known, for that is the microscope."""
    stacks, depths = layout.places(np.arange(n))
    out = np.zeros((n, 2))
    even = next((np.array(f.even) for f in found.values() if f.even_out), None)
    if even is not None:
        out = (depths - (len(layout.z_um) - 1) / 2)[:, None] * even
    for stack, f in found.items():
        here = np.flatnonzero(stacks == stack)
        out[here] = np.array(f.shifts)[depths[here]]
        for d, way in enumerate(f.during):
            if way:
                time, *by = np.transpose(way)
                frames = here[depths[here] == d]
                out[frames] += np.transpose([np.interp((frames + layout.first) % layout.frames, time, v) for v in by])
    return out


class _Dropped(Exception):
    """Something else is looked at now."""


@dataclass
class Job:
    rec: object  # playback.Recording; None when it is done, so that nothing holds its files
    layout: Layout
    stack: int
    part: float = 0.0  # share that is done
    waits: bool = False  # something is recorded
    found: Found | None = None
    error: str = ""


MANY = 150e6  # pixels that are looked at: with fewer it is done before other processes have started
LOADING = threading.Lock()  # held while scipy is loaded: two threads must not load the same modules in another order


class StackCheck:
    """Looks at z series in a thread, while waits() is False: raw data come first. What was found is kept as long as the program runs."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self._known: dict[tuple, Found] = {}
        self._job: Job | None = None
        self._closing = False
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()

    def look(self, rec, layout: Layout, stack: int = 0) -> Job:
        """Returns at once; the job says when something was found. It takes the place of the one before, which is given up."""
        job = self._job = Job(rec, layout, stack)
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="z series check", daemon=True)
            self._thread.start()
        self._wake.set()
        return job

    def leave(self) -> None:
        """Another recording is opened."""
        self._job = None
        self._wake.set()

    def _run(self) -> None:
        while not self._closing:
            job = self._job
            if job is None or job.rec is None:
                self._wake.wait()
                self._wake.clear()
                continue
            try:
                job.found = self._found(job)
            except _Dropped:
                continue
            except (Exception, MemoryError) as error:  # said in the window, never more
                job.error = str(error) or repr(error)
            job.rec = None

    def _found(self, job: Job) -> Found:
        def step(k, of):
            while (wait := bool(self.waits())) or self._closing or self._job is not job:
                if self._closing or self._job is not job:
                    raise _Dropped
                job.waits = wait
                self._wake.wait(0.2)
                self._wake.clear()
            job.waits, job.part = False, k / of
        step(0, 1)
        movies = [m for m in job.rec.movies if m.n == job.rec.movies[0].n]
        key = *((str(m.path), m.path.stat().st_mtime_ns) for m in movies), job.rec.layer, job.layout, job.stack
        if key not in self._known:
            with LOADING:
                from .stacklook import Alone, Together, look
            many = len(job.layout.z_um) * min(job.layout.frames, 48) * movies[0].width * movies[0].height
            self._known[key] = look(movies, job.layout, job.stack, step, Together if many > MANY else Alone)
        return self._known[key]

    def shutdown(self) -> None:
        self._closing = True
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
