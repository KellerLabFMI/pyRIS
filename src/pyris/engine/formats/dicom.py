"""DICOM (.dcm, .ima) of scanners, ultrasound and others, with the package pydicom (MIT). All files of a series in a folder are one recording: its first one is listed.

Images of the same place are a time series, those of different places a z series. The name of the person in the files is never read.
"""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

import numpy as np

from .. import foreign
from .extra import library
from .other import File, Part, names_of

ENDINGS = (".dcm", ".ima")
MOST_FILES = 100_000
SHAPE = ("Rows", "Columns", "SamplesPerPixel", "BitsAllocated", "PixelRepresentation")  # the same for all images of a recording
ABOUT = ["SeriesInstanceUID", "InstanceNumber", "AcquisitionNumber", "ImagePositionPatient", "ImageOrientationPatient", "NumberOfFrames", "Rows", "Columns", "SamplesPerPixel", "BitsAllocated", "BitsStored",
         "PixelRepresentation", "PixelSpacing", "FrameTime", "RepetitionTime", "ScanningSequence", "RescaleSlope", "RescaleIntercept", "PhotometricInterpretation", "SpacingBetweenSlices",
         "SharedFunctionalGroupsSequence", "PerFrameFunctionalGroupsSequence", "TransferSyntaxUID", "SeriesDescription"]
_known: OrderedDict = OrderedDict()  # (folder, when it changed): what _series gives
CODECS = {"1.2.840.10008.1.2.4.50": "jpeg8_decode", "1.2.840.10008.1.2.4.51": "jpeg_decode", "1.2.840.10008.1.2.4.57": "ljpeg_decode", "1.2.840.10008.1.2.4.70": "ljpeg_decode",
          "1.2.840.10008.1.2.4.80": "jpegls_decode", "1.2.840.10008.1.2.4.81": "jpegls_decode", "1.2.840.10008.1.2.4.90": "jpeg2k_decode", "1.2.840.10008.1.2.4.91": "jpeg2k_decode"}


def _head(path, tags):
    return library("pydicom").dcmread(path, stop_before_pixels=True, specific_tags=tags, defer_size=1 << 16)


def _numbers(x) -> tuple[float, ...]:
    try:
        return tuple(float(v) for v in x) if x is not None and not isinstance(x, (str, bytes)) else ()
    except TypeError:
        return (float(x),)


def _series(folder, names, stop=None) -> dict[str, str] | None:
    """{name: series, with the shape of its images} of all DICOM files of the folder. None: stop() said so, asked before each file, as a series can have thousands."""
    folder = Path(folder)
    key = str(folder), folder.stat().st_mtime_ns
    if key not in _known:
        out = {}
        for name in sorted(names)[:MOST_FILES]:
            if name.lower().endswith(ENDINGS):
                if stop is not None and stop():
                    return None
                try:
                    d = _head(folder / name, ["SeriesInstanceUID", *SHAPE, "ImageOrientationPatient"])
                    turned = [round(x, 2) for x in _numbers(d.get("ImageOrientationPatient"))]  # an overview has several directions
                    out[name] = f"{d.get('SeriesInstanceUID') or name} {[d.get(k) for k in SHAPE]} {turned}"
                except Exception:  # damaged: it is alone, and says so when it is opened
                    out[name] = name
        _known[key] = out
        while len(_known) > 50:
            _known.popitem(last=False)
    return _known[key]


def files_of(path) -> list[Path]:
    path = Path(path)
    try:
        series = _series(path.parent, os.listdir(path.parent))
    except ValueError:  # without the package
        return [path]
    return [path.with_name(n) for n, s in series.items() if s == series.get(path.name)] or [path]


def main_in(folder, name: str, names, stop=None) -> Path | None:
    folder = Path(folder)
    try:
        series = _series(folder, names, stop)
    except ValueError:
        return folder / name
    if series is None:
        return None
    return folder / next((n for n, s in series.items() if s == series.get(name)), name)


def _group(frame, shared, sequence: str, name: str):
    """A value that belongs to one image of several in a file, or to all of them."""
    for of in (frame, shared):
        some = of.get(sequence) if of is not None else None
        if some and some[0].get(name) is not None:
            return some[0].get(name)
    return None


class Dicom(File):
    def __init__(self, path):
        super().__init__(path)
        frames, first = [], None  # (acquisition, number, file, frame, place)
        across = None
        for file in files_of(self.path):
            try:
                d = _head(file, ABOUT)
            except Exception as error:
                if file == self.path:
                    raise ValueError(f"{self.path.name} is damaged: {foreign.words(error)[:200]}") from error
                continue
            if not d.get("Rows") or not d.get("Columns"):
                continue
            first = first or d
            shared = (d.get("SharedFunctionalGroupsSequence") or [None])[0]
            each = d.get("PerFrameFunctionalGroupsSequence") or []
            for k in range(int(d.get("NumberOfFrames") or 1)):
                own = each[k] if k < len(each) else None
                place = _numbers(d.get("ImagePositionPatient") or _group(own, shared, "PlanePositionSequence", "ImagePositionPatient"))
                turned = _numbers(d.get("ImageOrientationPatient") or _group(own, shared, "PlaneOrientationSequence", "ImageOrientationPatient"))
                if across is None and len(turned) == 6:
                    across = np.cross(turned[:3], turned[3:])
                z = round(float(np.dot(place, across)), 3) if len(place) == 3 and across is not None else None
                frames.append((int(d.get("AcquisitionNumber") or 0), int(d.get("InstanceNumber") or 0), file, k, z, d))
        if first is None:
            raise ValueError(f"{self.path.name} has no images.")
        frames.sort(key=lambda f: (f[0], f[1], f[2].name, f[3]))
        places = sorted({f[4] for f in frames if f[4] is not None})
        at: dict = {}
        known = len(places) > 1 and all(f[4] is not None for f in frames)
        if known:
            for f in frames:
                at.setdefault(places.index(f[4]), []).append(f)
        else:
            at, places = {0: frames}, [0.0]
        self._at, times = at, max(map(len, at.values()))
        steps = np.diff(places)
        shared = (first.get("SharedFunctionalGroupsSequence") or [None])[0]
        own = (first.get("PerFrameFunctionalGroupsSequence") or [None])[0]
        mm = _numbers(first.get("PixelSpacing") or _group(own, shared, "PixelMeasuresSequence", "PixelSpacing"))
        colours = int(first.get("SamplesPerPixel") or 1)
        bits, signed = int(first.get("BitsAllocated") or 16), int(first.get("PixelRepresentation") or 0)
        if bits not in (1, 8, 16, 32):
            raise ValueError(f"{self.path.name}: numbers of {bits} bits cannot be shown.")
        self._scaled = any(self._scale(f[5]) != (1.0, 0.0) for f in frames)
        dtype = np.dtype(np.float32) if self._scaled else np.dtype(f"{'i' if signed else 'u'}{max(1, bits // 8)}")
        rate, frame_ms, tr = 0.0, float(first.get("FrameTime") or 0), float(first.get("RepetitionTime") or 0)
        if frame_ms > 0:
            rate = 1000 / frame_ms
        elif tr > 0 and times > 1 and "EP" in str(first.get("ScanningSequence") or ""):  # fMRI: a volume each time
            rate = 1000 / tr
        self.parts = [Part(int(first.Rows), int(first.Columns), dtype, names_of([], 1, colours), times=times, depths=len(places), um=(mm[1] * 1000, mm[0] * 1000) if len(mm) == 2 else (0.0, 0.0),
                           step_um=float(np.median(steps)) * 1000 if len(steps) else 0.0, hz=rate, samples=colours,
                           missing={(t, z) for z, some in at.items() for t in range(len(some), times)})]
        self._last = (None, None)
        self.ready()

    @staticmethod
    def _scale(d) -> tuple[float, float]:
        slope = d.get("RescaleSlope")
        return float(slope if slope is not None else 1) or 1.0, float(d.get("RescaleIntercept") or 0)

    def plane(self, part, channel, time, depth, y0, y1):
        _, _, file, frame, _, about = self._at[depth][time]
        out = self._read(file, frame)
        if self._scaled:
            slope, more = self._scale(about)
            out = out.astype(np.float32) * np.float32(slope) + np.float32(more)
        return out

    def _read(self, file, frame):
        if self._last[0] != file:  # one file can have all images
            self._last = file, library("pydicom").dcmread(file, defer_size=1 << 20)
        d = self._last[1]
        codec = CODECS.get(str(getattr(d.file_meta, "TransferSyntaxUID", "")))
        if codec:
            import imagecodecs
            from pydicom.encaps import get_frame
            try:
                out = np.asarray(getattr(imagecodecs, codec)(get_frame(d.PixelData, frame, number_of_frames=int(d.get("NumberOfFrames") or 1))))
            except RuntimeError as error:  # what all errors of these decoders are
                raise ValueError(f"{Path(file).name} is damaged: {foreign.words(error)[:200]}") from error
            if d.get("PixelRepresentation") and out.dtype.kind in "iu":  # some of them give numbers with a sign as if they had none
                bits, wide = int(d.get("BitsStored") or 16), out.dtype.itemsize * 8
                out = out.view(f"i{out.dtype.itemsize}")
                out = out << (wide - bits) >> (wide - bits) if 0 < bits < wide else out
            return out
        from pydicom.pixels import pixel_array
        return pixel_array(d, index=frame)


def open_file(path) -> Dicom:
    library("pydicom")
    try:
        return Dicom(path)
    except (AttributeError, KeyError, TypeError, IndexError, ValueError, OverflowError) as error:
        if Path(path).name in str(error):
            raise
        raise ValueError(f"{Path(path).name} is damaged: {type(error).__name__} {foreign.words(error)[:200]}") from error
