"""Images of a scanner: fMRI as a time series at each slice, and anatomical images as a z series. NIfTI, Analyze, MGH, MINC, AFNI and PAR/REC, read with
nibabel (MIT). Read only.

All of it is in memory, because nothing in a compressed file can be read without what is before it. The slices are turned to the axes that all these programs share:
left to right of the person (R at the right side of the image), back to front, bottom to top. volumes() gives the numbers for engine/human/fmri.py.

The EEG that was recorded in the scanner at the same time is found by its name (engine/human/together.py).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..human import library
from ..resources import free_memory
from .other import UM, File, Part

CLOCK = {"msec": 1e-3, "usec": 1e-6}
OF_ALL = 0.6  # of the free memory may be used


class Volumes(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        nib = library("nibabel")
        image = nib.load(path)
        shape = image.shape + (1,) * (4 - len(image.shape))
        if len(image.shape) < 3 or int(np.prod(shape[4:], initial=1)) != 1:
            raise ValueError(f"{self.path.name} has {len(image.shape)} dimensions. Images with 3 or 4 can be shown.")
        header, bytes_ = image.header, float(np.prod(shape)) * 4
        if bytes_ > OF_ALL * free_memory():
            raise ValueError(f"{self.path.name} needs {bytes_ / 1e9:.1f} GB of memory. Close other programs, or cut the file into runs.")
        # the axes of the person, by turning and mirroring whole slices only: no value is calculated anew
        turn = nib.io_orientation(image.affine)
        data = np.asanyarray(image.dataobj)
        if data.dtype.names:
            raise ValueError(f"{self.path.name} has colours in place of values.")
        data = data.reshape(shape[:4])
        self.data = nib.orientations.apply_orientation(data, turn)
        if self.data.dtype not in (np.dtype(np.int16), np.dtype(np.uint8), np.dtype(np.uint16)):
            self.data = self.data.astype(np.float32, copy=False)
        self.affine = image.affine @ nib.orientations.inv_ornt_aff(turn, shape[:3])
        self.mm = np.sqrt((self.affine[:3, :3] ** 2).sum(0))
        space, clock = header.get_xyzt_units() if hasattr(header, "get_xyzt_units") else ("mm", "sec")
        self.mm = self.mm * UM.get(space, 1e3) / 1e3
        zooms = header.get_zooms()
        x, y, z, times = self.data.shape
        self.tr = float(zooms[3]) * CLOCK.get(clock, 1.0) if times > 1 and len(zooms) > 3 else 0.0
        if self.tr > 50:  # some programs write ms and call it s
            self.tr /= 1000
        self.in_mni = bool(hasattr(header, "get_sform") and int(header["sform_code"]) == 4) or "space-MNI" in self.path.name
        part = Part(y, x, self.data.dtype, ["BOLD" if times > 1 else "MRI"], times=times, depths=z, um=(self.mm[0] * 1e3, self.mm[1] * 1e3), step_um=self.mm[2] * 1e3,
                    hz=1 / self.tr if self.tr else 0.0)
        if times > 1 and not self.tr:
            part.notes.append("the file does not say the time between two volumes")
        self.parts.append(part)
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        """The front of the head is at the top."""
        return np.ascontiguousarray(self.data[:, ::-1, depth, time][:, y0:y1].T)


def open_file(path) -> Volumes:
    return Volumes(path)
