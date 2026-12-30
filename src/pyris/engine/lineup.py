"""Clocks of recordings whose files do not say them: those of the LabVIEW programs, of Iris and of Open Ephys. Read only, no Qt.

  image_starts(recorder)          two-photon: when each image began, from the signal of the frame galvo in the file of the auxiliary recorder
  by_sync(sources)                EEG: lined up by the sync pulses, which its board and the auxiliary recorder have both recorded
  by_exposures(sources, fps)      widefield: the clock of the auxiliary recorder, from the exposures of the camera that it has recorded
  image_numbers(path, ...)        widefield: which images are missing, from the image counter that a pco camera writes into every image

The galvo signal is read as the lab's analysis does it (get_frame_times of calliope and callioPY), so both find the same times. The sync pulses are found
by their pattern: how long they last and how far apart they are is random, so there is only one way in which the two rows of pulses fit.
"""

from __future__ import annotations

import numpy as np

GALVO, SYNC, SYNC_AT_BOARD, EXPOSURE = "framegalvo", "eegsync", "adc1", "camexp"  # names of the channels, in small letters
AT_ONCE = 32 * 1024 * 1024  # bytes
FIT_S = 0.003  # the same pulse in two files, or two gaps between pulses, differ by less
CLOCKS = 1e-3  # two clocks differ by less than this share
LATER = 20  # pulses that only one of the two has at the beginning
STAMP = 14  # pixels


def _channel(source, name: str) -> int | None:
    names = [n.strip().lower() for n, _ in source.channels]
    return names.index(name) if name in names else None


def _signal(source, channel: int, wait) -> np.ndarray:
    """One channel, as it is in the file."""
    data, step = source.data(), max(1, AT_ONCE // (source.dtype.itemsize * source.count))
    out = np.empty(source.samples, np.float32)
    for a in range(0, source.samples, step):
        wait()
        out[a:a + step] = data[a:a + step, channel]
    return out


# ------------------------------------------------------------------ two-photon
def image_starts(recorder, wait=lambda: None) -> np.ndarray | None:
    """The sample at which each image began. None: this was not recorded. The scanner makes some images more than are saved, at the end."""
    channel = _channel(recorder, GALVO)
    if channel is None or not recorder.samples:
        return None
    v = _signal(recorder, channel, wait)
    top, bottom = float(np.nanmax(v)), float(np.nanmin(v))
    if not top > 0 > bottom:
        return None
    high = np.flatnonzero(v > 0.75 * top)
    ends = high[np.flatnonzero(np.diff(high) > 10)]  # the last sample near the top, before the mirror flies back
    if len(ends) < 2:
        return None
    period = float(np.median(np.diff(ends)))
    first = float(np.argmax(v < 0.5 * bottom))  # the mirror goes to its first line
    if abs(first - ends[0]) > period:  # it was not at rest before
        first = ends[0] - period
    starts = ends - ends[0] + first
    return np.append(starts, starts[-1] + period)


# ------------------------------------------------------------------ EEG
def _edges(source, channel: int, wait) -> np.ndarray:
    """Samples at which the signal goes up."""
    v = _signal(source, channel, wait)
    low, high = np.nanpercentile(v[::max(1, len(v) // 100_000)], (1, 99))
    up = v > (low + high) / 2
    return np.flatnonzero(up[1:] & ~up[:-1]) + 1


def _match(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """The pulses that are the same in two files. a, b: s, each by its own clock."""
    best, most = None, 0.0
    for shift in range(-LATER, LATER + 1):
        x, y = a[max(0, shift):], b[max(0, -shift):]
        n = min(len(x), len(y))
        if n < 6:
            continue
        x, y = x[:n], y[:n]
        fits = float(np.mean(np.abs(np.diff(x) - np.diff(y)) < FIT_S))
        if fits > most:
            best, most = (x, y), fits
    if best is None or most < 0.95 or np.std(np.diff(best[0])) < 10 * FIT_S:  # pulses at even distances fit in many ways
        return None
    return best


def by_sync(sources, wait=lambda: None) -> None:
    """Boards that do not know when the start trigger came get the clock of the auxiliary recorder, if that one knows it."""
    recorder = next((s for s in sources if s.kind == "Aux" and s.known), None)
    theirs = _channel(recorder, SYNC) if recorder else None
    if theirs is None:
        return
    pulses = None
    for s in sources:
        if s.known or s.path.suffix != ".dat" or (own := next((c for name in (SYNC, SYNC_AT_BOARD) if (c := _channel(s, name)) is not None), None)) is None:
            continue
        if pulses is None:
            pulses = _edges(recorder, theirs, wait)
        same = _match(_edges(s, own, wait) / s.rate, pulses / recorder.rate)
        if same is None:
            s.words += ". The sync pulses in its file and in that of the auxiliary recorder do not fit together"
            continue
        at, there = same[0], recorder.time(same[1] * recorder.rate)
        slope, begin = np.polyfit(at - at[0], there, 1)
        off = np.abs(begin + slope * (at - at[0]) - there)
        if abs(slope - 1) > CLOCKS or off.max() > 2 * FIT_S:
            s.words += ". The sync pulses in its file and in that of the auxiliary recorder do not fit together"
            continue
        s.start, s.stretch, s.known, s.exact = round((at[0] - begin / slope) * s.rate), float(slope), True, True
        s.own = s.start
        s.words = f"Lined up by {len(at)} sync pulses that the auxiliary recorder has too. They fit to {1000 * off.max():.1f} ms"


# ------------------------------------------------------------------ widefield
def by_exposures(sources, fps: float, wait=lambda: None) -> None:
    """The length of the start trigger gives the clock of the auxiliary recorder only to one image, because the camera may take one more or one less while it
    is high. The distance of the exposures gives it to a sample. fps: images of one channel per second, by the clock of the imaging computer."""
    recorder = next((s for s in sources if s.kind == "Aux" and s.known), None)
    channel = _channel(recorder, EXPOSURE) if recorder else None
    if channel is None or not fps:
        return
    at = _edges(recorder, channel, wait)
    at = at[(at >= recorder.start) & (at < (recorder.stop or recorder.samples))]
    if len(at) < 100:
        return
    steps = np.diff(at)
    usual = float(np.median(steps))
    if steps.max() > 1.5 * usual or steps.min() < 0.5 * usual:  # some were not seen
        return
    seconds = (at[-1] - at[0]) / recorder.rate / len(steps)
    channels = max(1, round(1 / fps / seconds))  # they take turns
    stretch = 1 / fps / channels / seconds
    if abs(stretch - 1) > CLOCKS:
        return
    recorder.stretch, recorder.exact = float(stretch), True
    recorder.words = (f"Lined up by the start trigger, and by {len(at)} exposures of the camera. The first began "
                      f"{1000 * recorder.time(int(at[0])):.0f} ms after the trigger")


def image_numbers(path, layout, wait=lambda: None) -> np.ndarray | None:
    """The number of each image, counted from the first one: 0, 1, 2, 5 if two are missing after the third. None: the camera did not write its counter into
    the images, or it does not go up evenly. layout: of the .wid or .nwb file, see combine.py."""
    if layout.size < 2 * STAMP or layout.rows < 3:
        return None
    raw = np.empty((layout.rows, STAMP), np.uint16)
    record = layout.lead + layout.size
    with open(path, "rb", buffering=0) as f:
        for i in range(layout.rows):
            if i % 1000 == 0:
                wait()
            f.seek(layout.head + i * record + layout.lead if layout.offsets is None else int(layout.offsets[i]))
            raw[i] = np.frombuffer(f.read(2 * STAMP), "<u2")
    raw &= 0xFF
    high, low = raw >> 4, raw & 0x0F
    if high.max() > 9 or low.max() > 9:
        return None
    d = (high * 10 + low).astype(np.int64)
    if not (np.isin(d[:, 4], (19, 20)).all() and ((d[:, 6] >= 1) & (d[:, 6] <= 12) & (d[:, 7] >= 1) & (d[:, 7] <= 31)).all()):
        return None
    steps = np.diff(d[:, :4] @ np.array([1_000_000, 10_000, 100, 1]))
    usual = int(np.median(steps))  # 2: every other image is of the other channel
    if usual < 1 or (steps < 1).any() or (steps % usual).any():
        return None
    return np.r_[0, np.cumsum(steps // usual)]
