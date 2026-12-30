"""The file with every photon: .ptu, the format of PicoQuant, which their SymPhoTime and other programs for lifetimes read. Its records are those of the
unit, unchanged. In front of them are tags with a name, a number, a type and a value; `pyRIS_Details` has, as JSON, all that is needed to make the images again.

The header has its final length from the start, so that the photons can follow at once. At the end only values are written into it. After a crash the
number of records is missing in it, and the size of the file says it.

The functions that read also take a file that is inside the NWB file of a recording: S1-T5.nwb/S1-T5_photons.ptu, see nwbtypes/photons.py.
"""

from __future__ import annotations

import io
import json
import os
import struct
import time
from pathlib import Path

import numpy as np

from ...growing import GrowingFile

EMPTY, BOOL, INT, FLOAT, TIME, TEXT = 0xFFFF0008, 0x00000008, 0x10000008, 0x20000008, 0x21000008, 0x4001FFFF
DETAILS = "pyRIS_Details"


def _tag(name: str, kind: int, value=0, room: int = 0) -> bytes:
    head = struct.pack("<32siI", name.encode("ascii"), -1, kind)
    if kind == TEXT:
        text = str(value).encode("utf-8") + b"\0"
        room = -(-max(room, len(text)) // 8) * 8
        return head + struct.pack("<q", room) + text.ljust(room, b"\0")
    return head + (struct.pack("<d", value) if kind in (FLOAT, TIME) else struct.pack("<q", int(value)))


class PtuWriter:
    def __init__(self, path, unit: dict, details: dict, room: int = 8192):
        """unit: {"model", "serial", "record_type", "resolution_ps", "divider", "sync_hz", "line_marker", "frame_marker"}. room: bytes for the details."""
        self.path, self.records = Path(path), 0
        width, height = details["pixels"], details["lines"]
        now = time.time() / 86400 + 25569  # days since 30 December 1899
        tags = [("File_GUID", TEXT, "{00000000-0000-0000-0000-000000000000}"), ("File_CreatingTime", TIME, now), ("CreatorSW_Name", TEXT, "pyRIS"),
                ("CreatorSW_Version", TEXT, "1"), ("Measurement_Mode", INT, 3), ("Measurement_SubMode", INT, 3),
                ("HW_Type", TEXT, unit["model"]), ("HW_SerialNo", TEXT, unit["serial"]), ("HWSync_Divider", INT, unit["divider"]),
                ("MeasDesc_Resolution", FLOAT, unit["resolution_ps"] * 1e-12), ("MeasDesc_GlobalResolution", FLOAT, unit["divider"] / unit["sync_hz"]),
                ("TTResult_SyncRate", INT, unit["sync_hz"]), ("TTResultFormat_TTTRRecType", INT, unit["record_type"]), ("TTResultFormat_BitsPerRecord", INT, 32),
                ("ImgHdr_Dimensions", INT, 3), ("ImgHdr_PixX", INT, width), ("ImgHdr_PixY", INT, height), ("ImgHdr_BiDirect", BOOL, -1),
                ("ImgHdr_LineStart", INT, unit["line_marker"]), ("ImgHdr_Frame", INT, unit["frame_marker"])]
        data, self._at = b"PQTTTR\0\0" + b"1.0.00\0\0", {}
        for name, kind, value in tags:
            self._at[name] = len(data)
            data += _tag(name, kind, value)
        for name, piece in (("TTResult_NumberOfRecords", _tag("TTResult_NumberOfRecords", INT)), (DETAILS, _tag(DETAILS, TEXT, json.dumps(details), room))):
            self._at[name] = len(data)
            data += piece
            self._room = len(piece) - 48
        self._f, self._closed = GrowingFile(self.path), False
        self._f.append(data + _tag("Header_End", EMPTY))

    def write(self, records: np.ndarray) -> None:
        """If the disk does not take them (OSError), they can be given again."""
        self._f.append(np.ascontiguousarray(records, "<u4"))
        self.records += len(records)

    def close(self, details: dict | None = None, pulse_s: float | None = None) -> None:
        """pulse_s: time from one counted pulse to the next, as the lines have shown it."""
        if self._closed:
            return
        self._closed = True
        try:
            self._put("TTResult_NumberOfRecords", struct.pack("<q", self.records))
            if pulse_s:
                self._put("MeasDesc_GlobalResolution", struct.pack("<d", pulse_s))
            if details is not None:
                text = json.dumps(details).encode("utf-8")
                if len(text) >= self._room:
                    raise ValueError("the details of the photon file do not fit into it")
                self._put(DETAILS, text.ljust(self._room, b"\0"), 48)
        finally:
            self._f.close()

    def _put(self, name, data, after=40) -> None:
        self._f.write_at([(self._at[name] + after, data)], self._f.size)


def _inside(path):
    """The place in an NWB file, or None: it is a file of its own."""
    if not Path(path).parent.is_file():
        return None
    from ...nwbtypes.photons import Inside
    return Inside(path)


def exists(path) -> bool:
    try:
        if (place := _inside(path)) is None:
            return Path(path).exists()
    except OSError:
        return False
    with place:
        return True


def _head(path):
    if (place := _inside(path)) is None:
        return open(path, "rb")
    with place:
        return io.BytesIO(place.kept["head"][()].tobytes())


def count_records(path) -> int:
    if (place := _inside(path)) is None:
        return (os.path.getsize(path) - read_header(path)[1]) // 4
    with place:
        return place.count


def read_header(path) -> tuple[dict, int]:
    """(tags, where the records begin). ValueError if it is no such file."""
    out = {}
    with _head(path) as f:
        if f.read(8) != b"PQTTTR\0\0":
            raise ValueError(f"{Path(path).name} is no .ptu file.")
        f.read(8)
        while True:
            head = f.read(48)
            if len(head) < 48:
                raise ValueError(f"The header of {Path(path).name} has no end.")
            name, index, kind = struct.unpack("<32siI", head[:40])
            name, value = name.split(b"\0")[0].decode("ascii", "replace"), struct.unpack("<q", head[40:])[0]
            if name == "Header_End":
                return out, f.tell()
            if kind in (FLOAT, TIME):
                value = struct.unpack("<d", head[40:])[0]
            elif kind == TEXT:
                value = f.read(value).split(b"\0")[0].decode("utf-8", "replace")
            elif kind in (0x2001FFFF, 0x4002FFFF, 0xFFFFFFFF):  # lists of numbers, wide text, bytes: not needed here
                f.seek(value, 1)
                continue
            out[name if index < 0 else f"{name}({index})"] = value


def details_of(path) -> dict:
    """What pyRIS wrote into its header. ValueError if another program made the file."""
    tags, _ = read_header(path)
    if DETAILS not in tags:
        raise ValueError(f"{Path(path).name} was not recorded with pyRIS, so it does not say how the scanner moved.")
    return json.loads(tags[DETAILS])


def read_records(path, size: int = 1 << 21):
    """Pieces of the records, one after the other."""
    if (place := _inside(path)) is not None:
        from ...nwbtypes.photons import records
        with place:
            yield from records(place.series, place.kept)
        return
    _, at = read_header(path)
    with open(path, "rb") as f:
        f.seek(at)
        while len(data := f.read(4 * size)) >= 4:
            yield np.frombuffer(data[:len(data) // 4 * 4], "<u4")
