"""The size of a pixel and the length of the focus of any two-photon microscope, found out from its recordings when nobody has measured them.

From one z series with averaged depths (`from_series`). The only length that is known is the step in z. So the focus is measured along z, on dendrites and
axons that are thinner than it. How wide it is then follows from optics: a focus of a certain length has a certain width. That width, counted in pixels along
both axes of the image, gives the size of a pixel. How wide a pixel is beside its height is usually known, because the scanned field is a square. If it is not,
lines in all directions tell it, but much less well.

From two images between which the stage has moved by a known distance (`from_moves`): this is a real length in the plane, and much more exact.

What is known is held in `Scale`, each value with its error and with what it came from. `advice` says what to record for what is missing.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage, optimize

from . import psf_guess
from .sharpen import noise_of

NM, WATER = 920.0, 1.333  # wavelength and refractive index, if they are not known
THICK_UM2 = 0.087  # square of the width that the thin processes add to the focus: a cylinder of 0.5 µm
ROUNDS, PLACES, LEAST = 6, 300, 12
THIN = 0.2  # share of the lines, in each direction, that are thinner than the width that counts
SAME = 0.01  # change of a round after which it has ended
OPTICS = 0.2  # error of a size that comes from the length of the focus: how the light fills the objective, and the tissue
SHAPE = 0.2  # and of its shape, if that comes from the lines: in 34 z series of one microscope they made a pixel 1.6 to 6.6 times as high as wide, where it is 1.9
SMALLEST, LARGEST = 0.02, 5.0  # µm of a pixel
MOVE = 0.02  # error of a size that comes from a move of the stage, at least
STILL = 3  # pixels: an image that has moved by no more than this has not moved
CLEAR = 1.5  # the place where two images agree, against the next best one


@dataclass(frozen=True)
class Scale:
    """um_per_px: x, y. error: share of the size that it can be wrong by, about. focus_um: length in z and width, full widths at half height; 0: not known."""
    um_per_px: tuple = (0.0, 0.0)
    error: float = 0.0
    focus_um: tuple = (0.0, 0.0)
    how: str = ""  # "z series", "stage"
    square: bool = False  # the shape of a pixel was not measured: the scanned field was taken for a square
    why: str = ""  # nothing was found

    def __bool__(self) -> bool:
        return not self.why


def focus(na: float, nm: float = NM, index: float = WATER, photons: int = 2) -> tuple:
    """(length in z, width) of the two-photon focus in µm, for an objective that the light fills: the usual
    approximation (Zipfel et al., Nat. Biotechnol. 21, 1369, 2003). The diffraction integral of Richards and Wolf gives the same within 3 % (NA 0.3 to 1.2, water, 920 nm).
    With three photons it is narrower by the root of 2/3 both ways."""
    lam = nm / 1000
    wide = 0.32 * lam / (photons ** 0.5 * na) if na <= 0.7 else 0.325 * lam / (photons ** 0.5 * na ** 0.91)
    long_ = 0.532 * lam / photons ** 0.5 / (index - np.sqrt(index ** 2 - na ** 2))
    full = 2 * np.log(2) ** 0.5
    return long_ * full, wide * full


def width_for(length_um: float, nm: float = NM, index: float = WATER, photons: int = 2) -> float:
    """The width of a focus of this length."""
    low, high = 0.05, index - 1e-6
    if length_um <= focus(high, nm, index, photons)[0]:
        return focus(high, nm, index, photons)[1]
    return focus(optimize.brentq(lambda na: focus(na, nm, index, photons)[0] - length_um, low, high), nm, index, photons)[1]


def from_series(images: np.ndarray, step_um: float, nm: float = NM, index: float = WATER, step=lambda done, of: None, aspect: float = 0.0,
                photons: int = 2) -> Scale:
    """images [depth, line, pixel], averaged and in line with each other. aspect: width / height of a pixel; 0: not known."""
    if step_um <= 0:
        return Scale(why="Enter the step in z.")
    if len(images) < 8 or step_um * len(images) < 12:
        return Scale(why="The z series has too few depths: at least 8, over at least 12 µm.")
    noise = noise_of(images)
    dx, dy = (0.9 / px for px in _small(images))  # to begin with
    if aspect > 0:
        dx, dy = (dx * dy * aspect) ** 0.5, (dx * dy / aspect) ** 0.5
    last = None
    for k in range(ROUNDS):
        size = step_um, dy, dx
        lines = []
        ats = psf_guess.places(images, size, PLACES)
        for i, at in enumerate(ats):
            step(k * PLACES + i, ROUNDS * PLACES)
            one = psf_guess.line_at(images, size, at, noise)
            if not isinstance(one, str):
                lines.append(one)
        if len(lines) < LEAST:
            if k < 2:  # with pixels that are taken too large the lines look wider than a focus can be, and the other way round
                dx, dy = dx * 0.75, dy * 0.75
                continue
            return Scale(why=f"It shows too few thin, bright dendrites or axons ({len(lines)} of the {LEAST} that are needed).")
        lines = np.array(lines)
        wide_x, wide_y = _widths(lines) if aspect <= 0 else (float(np.quantile(lines[:, 0], THIN)),) * 2
        thin = np.argsort(lines[:, 0])[:max(8, int(0.4 * len(lines)))]
        long_ = float(np.median(lines[thin, 1]))
        true = np.hypot(width_for(long_, nm, index, photons), THICK_UM2 ** 0.5)
        by_x, by_y = (float(np.clip(true / w, 0.5, 2)) for w in (wide_x, wide_y))
        dx, dy = dx * by_x, dy * by_y
        if not (SMALLEST < dx < LARGEST and SMALLEST < dy < LARGEST):
            return Scale(why="The lines in it do not look like those of a two-photon microscope.")
        last = Scale((float(dx), float(dy)), OPTICS if aspect > 0 else float(np.hypot(OPTICS, SHAPE)), (long_, float(width_for(long_, nm, index, photons))), "z series", square=aspect > 0)
        if max(abs(by_x - 1), abs(by_y - 1)) < SAME:
            break
    return last or Scale(why="It shows too few thin, bright dendrites or axons.")


def _small(images) -> tuple:
    """How many pixels wide the smallest things are, along x and y: where the likeness of neighbours is down to one half."""
    a, out = images.max(0).astype(np.float64), []
    for axis in (1, 0):
        d = a - ndimage.gaussian_filter1d(a, 8, axis=axis)
        d = np.minimum(d, np.percentile(d, 99.5))
        alike = np.array([(d * np.roll(d, k, axis)).mean() for k in range(20)])
        alike = alike[1:] / max(2 * alike[1] - alike[2], 1e-9)  # without the noise, which is only in a pixel itself
        k = int(np.argmax(alike < 0.5)) if (alike < 0.5).any() else len(alike) - 1
        before = alike[k - 1] if k else 1.0
        out.append(max(1.0, (k + (before - 0.5) / max(before - alike[k], 1e-9)) / 2 ** 0.5))
    return tuple(out)


def _widths(lines) -> tuple:
    """Width of thin lines, measured along x and along y, if the size of a pixel is wrong by another factor in each. lines: rows of psf_guess.line_at."""
    across = np.stack([np.sin(lines[:, 2]) ** 2, np.cos(lines[:, 2]) ** 2], 1)  # a line along x is measured along y
    squares = lines[:, 0] ** 2
    two = np.full(2, np.quantile(squares, THIN))
    for _ in range(100):  # regression of a quantile
        left = squares - across @ two
        weight = np.where(left > 0, THIN, 1 - THIN) / np.maximum(np.abs(left), 1e-2 * two.mean())
        two = np.linalg.solve((across * weight[:, None]).T @ across + 1e-9 * np.eye(2), (across * weight[:, None]).T @ squares)
        two = np.maximum(two, 1e-3)
    return tuple(two ** 0.5)


def shift_between(before: np.ndarray, after: np.ndarray) -> tuple[float, float]:
    """(pixels in x, pixels in y) that the image has moved, for averaged images of the same place."""
    a, b = (np.asarray(v, np.float64) for v in (before, after))
    if a.shape != b.shape:
        raise ValueError("The two images do not have the same number of pixels.")
    window = np.outer(*(np.hanning(n) for n in a.shape))
    a, b = ((v - ndimage.gaussian_filter(v, 12)) for v in (a, b))
    fa, fb = (np.fft.rfft2(v * window / (v.std() or 1), [2 * n for n in v.shape]) for v in (a, b))
    cross = np.conj(fa) * fb
    like = np.fft.irfft2(cross / np.maximum(np.abs(cross), 1e-3 * np.abs(cross).max()) ** 0.5, [2 * n for n in a.shape])
    for y in range(-STILL, STILL + 1):  # what does not move with the stage: dirt, the pattern of a detector
        like[y, np.arange(-STILL, STILL + 1)] = -np.inf
    y, x = np.unravel_index(like.argmax(), like.shape)
    peak = like[y, x]
    far = np.ones_like(like, bool)
    far[np.ix_(np.arange(y - 6, y + 7) % like.shape[0], np.arange(x - 6, x + 7) % like.shape[1])] = False
    if peak < CLEAR * like[far].max():
        raise ValueError("The same place is not found in both images. Average more frames, or move the stage less: a tenth to a third of the image.")

    def fine(low, middle, high):
        bend = low - 2 * middle + high
        return 0.5 * (low - high) / bend if np.isfinite(bend) and bend < 0 else 0.0
    dy = y + fine(like[y - 1, x], peak, like[(y + 1) % like.shape[0], x])
    dx = x + fine(like[y, x - 1], peak, like[y, (x + 1) % like.shape[1]])
    return tuple(float(v - 2 * n if v > n else v) for v, n in ((dx, a.shape[1]), (dy, a.shape[0])))


def from_moves(along_x: tuple | None, along_y: tuple | None, x_um: float, y_um: float, shape_xy=(0.0, 0.0)) -> Scale:
    """along_x: pixels (x, y) that the image has moved when the stage went x_um along x; along_y the same. One of them may be missing: then the other axis
    comes from the shape of a pixel, if a z series has shown it (shape_xy: its um_per_px)."""
    if along_x is None and along_y is None:
        return Scale(why="No move of the stage was given.")
    if along_x is not None and along_y is not None:
        # the image can be turned against the stage: (x dx)² + (y dy)² = distance², for both moves
        squares = np.array([along_x, along_y]) ** 2
        try:
            two = np.linalg.solve(squares, np.array([x_um, y_um]) ** 2)
        except np.linalg.LinAlgError:
            two = np.array([-1.0, -1.0])
        if two.min() <= 0:
            return Scale(why="The two moves do not fit together: was the stage moved along x once and along y once?")
        um = two ** 0.5
        moved = min(np.abs(along_x).max(), np.abs(along_y).max())
    else:
        if min(shape_xy) <= 0:
            return Scale(why="One move says the size of a pixel only along one axis. Move the stage along the other one, too.")
        px, far = (along_x, x_um) if along_x is not None else (along_y, y_um)
        um = np.array(shape_xy) * far / np.hypot(px[0] * shape_xy[0], px[1] * shape_xy[1])
        moved = np.abs(px).max()
    return Scale(tuple(float(v) for v in um), max(MOVE, 1.0 / max(moved, 1e-6)), how="stage")


# ------------------------------------------------------------------ what to record
RECORD = {  # what is wanted: (words, steps)
    "stage": ("The size of a pixel, exactly: move the stage by a known distance", (
        "Choose a field with many cell bodies or dendrites. The animal has to be quiet: best is anaesthesia or a fixed slice.",
        "Record about 200 frames at one depth.",
        "Move the stage by a known distance along x, between a tenth and a third of the width of the image, for example 20 µm. Record 200 frames at the same depth.",
        "Go back, then do the same along y. Always arrive from the same side: then the play of the stage does not count.",
        "Do this for each zoom that you use.",
        "On a setup with pyRIS, Size of a pixel in the Stage panel does all this step by step.")),
    "series": ("The focus, and an estimate of the size of a pixel: a z series of thin dendrites", (
        "Choose a place with thin, bright dendrites or axons that run in all directions, away from cell bodies.",
        "Record at least 30 µm in steps of 1 µm or finer, with about 100 frames for each depth.",
        "Record a second one elsewhere: if both give the same values, you can rely on them more.")),
    "beads": ("The PSF, exactly: fluorescent beads", (
        "Use beads of 0.1 to 0.2 µm in agarose, below a cover glass as thick as the one that you image through.",
        "Record a z series in steps of 0.5 µm or finer, with pixels of 0.1 to 0.2 µm, at the wavelength and with the objective of your recordings.",
        "Record beads in the middle of the field and near its corners: the PSF is often longer and tilted there.",
        "On a setup with pyRIS, the section PSF of the two-photon settings does all this step by step.")),
}


def advice(scale: Scale | None, psf_measured: bool = False) -> list[str]:
    """The keys of RECORD that would help most, the first one first."""
    exact = scale is not None and bool(scale) and scale.how == "stage"
    out = [] if exact else ["stage"]
    if scale is None or not scale or scale.focus_um[0] <= 0:
        out.append("series")
    return out + ([] if psf_measured else ["beads"])


def words(scale: Scale) -> str:
    """What was found, how sure it is, and from what."""
    if not scale:
        return scale.why
    x, y = scale.um_per_px
    out = f"A pixel is {x:.3g} µm wide and {y:.3g} µm high, right within about {100 * scale.error:.0f} %"
    if scale.how == "stage":
        return f"{out}. It comes from how far the image moved with the stage."
    long_, wide = scale.focus_um
    return (f"{out}. This is an estimate: the thinnest dendrites are {long_:.1f} µm long in z, a focus of this length is about {wide:.2g} µm wide by the laws of optics, "
            "and the size of a pixel follows from how many pixels that is. "
            + ("The scanned field was taken for a square." if scale.square else "Its height beside its width is the least sure."))
