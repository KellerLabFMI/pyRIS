"""The files of a recording, as the LabVIEW program AuxRec writes them. calliopy reads them (load_lvd, parse_ach).

.lvd  big-endian doubles. Four of them come first: samples per second, number of channels, start as the number
      YYYYMMDDhhmmss, input range in volts. Then the samples in volts, all channels of one sample next to each other.
.ach  text, `name = "value"` under [main], lines end in CR LF. The names were compared with a file of rig 2 from 2023.
      The settings of the VR controller, which AuxRec also puts there, are missing: pyRIS does not know them.
      Lines that begin with pyris. are new.
"""

from __future__ import annotations

import datetime
from pathlib import Path

import numpy as np

from ..endings import said
from ..growing import GrowingFile
from ..savefile import write_text

BIG = np.dtype(">f8")
HEAD = 32  # bytes before the samples


class LvdWriter:
    """A write that failed (OSError) counts as not done: the same samples can be given again."""

    def __init__(self, path, rate: float, channels: int, started: datetime.datetime, range_v: float):
        self.path, self.channels, self.samples = Path(path), channels, 0
        self._file, self._open = GrowingFile(self.path), True  # never over an older file
        self._head = _bytes([rate, channels, float(started.strftime("%Y%m%d%H%M%S")), range_v])
        try:
            self._append()
        except OSError:  # it goes in front of the first samples
            pass

    def _append(self, *pieces) -> None:
        self._file.append(self._head, *pieces)
        self._head = b""

    def write(self, block: np.ndarray) -> None:
        if block.ndim != 2 or block.shape[1] != self.channels:
            raise ValueError(f"{block.shape} are not samples of {self.channels} channels")
        self._append(_bytes(block))
        self.samples += len(block)

    def close(self) -> None:
        if self._open:
            if self._head:
                self._append()
            self._file.close()
            self._open = False


def _bytes(values) -> bytes:
    return np.ascontiguousarray(values, dtype=BIG).tobytes()


def about(f, samples: int, recorded_as: str) -> dict:
    """The lines about a recording that every .ach file has. f: core._File or engine._File."""
    p, trigger = f.part, f.cfg["trigger"]
    return {"trigger_channel": trigger["channel"], "trigger_threshold": trigger["threshold_v"],
            "samples": samples, "samples_before_trigger": p.rise - p.first, "samples_trigger_high": "" if p.fall is None else p.fall - p.rise,
            "started": f.started.isoformat(timespec="milliseconds"), "recorded_as": recorded_as, "problems": "; ".join(f.problems),
            **({"raw_ending": own} if (own := said(f.raw, ".lvd")) else {}),
            **({"channels_not_saved": ", ".join(f.left_out)} if f.left_out else {})}


def write_ach(path, cfg: dict, rate: float, stack_id: int | None, computer: str, extra: dict,
              vr: dict | None = None) -> None:
    """cfg: "channels" are those in the .lvd file, in its order. extra: new lines, their names begin with pyris. vr: lines of the VR controller, with their names."""
    a = cfg["analog_in"]
    lines = ["[main]"]

    def put(name, value):
        lines.append(f'{name} = "{_plain(value)}"')
    for n, c in enumerate(cfg["channels"]):
        put(f"auxrec.channel{n}", c["name"])
        for key in ("values", "key", "description"):
            put(f"auxrec.channel{n}.{key}", c.get(key) or "")
        put(f"auxrec.channel{n}.physical_channel", f"{a['device']}/{c['input']}")
    put("auxrec.dynamicRange", f"{float(a['range_v']):g}")
    put("auxrec.scanrate", repr(float(rate)).removesuffix(".0"))  # all digits: exactly the number at the beginning of the .lvd file
    put("auxrec.pcname", computer)
    put("auxrec.expid", "" if stack_id is None else stack_id)
    for name, value in (vr or {}).items():
        put(name, value)
    for name, value in extra.items():
        put(f"pyris.{name}", value)
    write_text(path, "\r\n".join(lines) + "\r\n", newline="")


def _plain(value) -> str:
    return " ".join(str(value).replace('"', "'").split())


def read_head(path) -> tuple[float, int]:
    """(samples per second, number of channels). OSError or ValueError if it is no such file."""
    head = np.fromfile(path, BIG, 4)
    if len(head) < 4 or not (0 < head[0] < 1e7 and 1 <= head[1] <= 1000 and head[1] == int(head[1])):
        raise ValueError(f"{Path(path).name} is not a recording of the auxiliary recorder")
    return float(head[0]), int(head[1])


def read_ach(path) -> dict[str, str]:
    """All lines of the text file, by their names."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        name, sign, value = line.partition("=")
        if sign:
            out[name.strip()] = value.strip().strip('"')
    return out
