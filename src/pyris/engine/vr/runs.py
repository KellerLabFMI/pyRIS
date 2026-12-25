"""What the auxiliary recorder needs for the .vrd file beside a recording: the runs in the 2D tunnel with its length, or the sparse noise.

The virtual reality does not know when a recording begins. So it writes all that it shows with the time into a small file (setting `stimulus_file`),
again every second and after every reward, and the recorder takes from it what falls into a recording (vrd_files). Both programs run on the same
computer. The dots of the sparse noise are too many for that: they go into a .vrd file of their own as they are shown, and the recorder copies it.
"""

from __future__ import annotations

import datetime
import json
import threading
import time
from pathlib import Path

from ..savefile import read_bytes, write_text

EVERY_S = 1.0
FRESH_S = 5.0  # not written for longer: the virtual reality has ended without saying so
KEEP_S = 24 * 3600.0  # longer than any recording
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")  # whatever the language of Windows


class Runs:
    """The part of the virtual reality. begin() and end() only take notes; add(), frame() and save() use the disk, so call them where that may take a while."""

    def __init__(self, file: Path):
        self.file = Path(file)
        self.problem = ""
        self._shows: list[dict] = []
        self._lock = threading.Lock()
        self._changed, self._saved = False, 0.0
        self._noise = None  # the open file

    def begin(self, kind: str, cfg: dict) -> None:
        """kind: tunnel_2d or sparse_noise; cfg: its settings."""
        self.end()
        now = time.time()
        show = {"kind": kind, "since": now, "until": None}
        if kind == "tunnel_2d":
            show.update(length=float(cfg["length"]), units_per_volt=cfg["units_per_volt"], right_deg_per_volt=cfg["right_deg_per_volt"],
                        target_interval_s=float(cfg["training"]["interval_s"]), events=[])
        else:
            show.update(file=str((self.file.parent / "vr_noise" / f"noise_{datetime.datetime.fromtimestamp(now):%Y%m%d_%H%M%S_%f}.vrd").resolve()),
                        frame_s=float(cfg["frame_s"]), total_s=float(cfg["total_s"]), size=int(cfg["size"]))
        with self._lock:
            self._shows = [s for s in self._shows if (s["until"] or now) > now - KEEP_S] + [show]
            self._changed = True

    def end(self) -> None:
        with self._lock:
            if self._shows and self._shows[-1]["until"] is None:
                self._shows[-1]["until"] = time.time()
                self._changed = True

    def add(self, event: dict) -> None:
        """A reward or another length, see tunnels.Tunnel2D.told, with its time `at`."""
        with self._lock:
            show = next((s for s in reversed(self._shows) if s["kind"] == "tunnel_2d" and s["since"] <= event["at"]), None)
            if show is not None:
                show["events"].append(event)
                self._changed = True
        self.save()

    def frame(self, dots: list) -> None:
        """One of the sparse noise. A line for each, as noise_VR.py wrote them. OSError if that is not possible."""
        with self._lock:
            show = next((s for s in reversed(self._shows) if s["kind"] == "sparse_noise"), None)
        if show is None:
            return
        if self._noise is None or self._noise.name != show["file"]:
            self._close()
            Path(show["file"]).parent.mkdir(parents=True, exist_ok=True)
            self._noise = open(show["file"], "w", encoding="utf-8", newline="\r\n")  # noqa: SIM115: stays open while it is shown
            self._noise.write(f"[main]\nSTIM_DUR = {show['frame_s']:g}\nTOTAL_DUR = {show['total_s']:g}\nSTIM_SIZE = {show['size']}\n\n"
                              "--patch locations triplet code [x,y,color]\n")
        self._noise.write(str([list(d) for d in dots]) + "\n")
        self._noise.flush()

    def save(self) -> None:
        """If there is something new, or while something is shown that the recorder has to know."""
        now = time.time()
        with self._lock:
            on = bool(self._shows) and self._shows[-1]["until"] is None
            if not self._changed and not (on and now - self._saved > EVERY_S):
                return
            text, self._changed, self._saved = json.dumps({"written": now, "shows": self._shows}), False, now
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            write_text(self.file, text, safe=False)
            self.problem = ""
        except OSError as error:
            self.problem = str(error)
            self._changed = True

    def _close(self) -> None:
        if self._noise is not None:
            self._noise.close()
            self._noise = None

    def close(self) -> None:
        self.end()
        self.save()
        self._close()


# ------------------------------------------------------------------ the part of the recorder
def shown(file, since: float, until: float) -> list[dict]:
    """What was on the screen between these times (time.time()). ValueError or OSError if that cannot be known."""
    try:
        data = json.loads(read_bytes(file))
    except FileNotFoundError:
        return []
    out = []
    for s in data["shows"]:
        ended = s["until"] or (data["written"] if time.time() - data["written"] > FRESH_S else time.time())
        if s["since"] < until and ended > since:
            out.append({**s, "until": s["until"]})
    return out


def _when(at: float) -> str:
    t = datetime.datetime.fromtimestamp(at)
    return f"{t.day:02d}-{MONTHS[t.month - 1]}-{t:%Y %H:%M:%S}"


def tunnel_text(shows: list[dict], since: float, until: float, head: dict) -> str:
    """The .vrd file of a recording: a section for its beginning and one for each new length, in them the runs. The names are those of
    RewardController.vi and automated_tunnel_2d.py. A run stands in the section with the length that it had."""
    lines, n = [], 0

    def section(at, length, initial, target, rewards, interval):
        lines.extend(["", f"[{_when(at)}]", f"Current_Length = {length:g}", f"Initial_Length = {initial:g}", f"Target_IRI = {target:g}",
                      f"n_Rewards = {rewards}", f"Curr_IRI = {interval:.3f}"])
    for show in shows:
        begin, target = max(since, show["since"]), show["target_interval_s"]
        now = {"length": show["length"], "initial": show["length"], "rewards": 0, "interval_s": 0.0}
        for e in show["events"]:
            if e["at"] < begin:
                now = e
        section(begin, now["length"], now["initial"], target, now["rewards"], now["interval_s"])
        if not n and head:
            lines.extend(f"{k} = {v}" for k, v in {**head, "read(0)": _when(begin), "m_scale": show["units_per_volt"], "r_scale": show["right_deg_per_volt"],
                                                  "X_range": 2}.items())
            head = {}
        length = now["length"]
        for e in show["events"]:
            if not begin <= e["at"] <= until:
                continue
            if e["run"]:
                n += 1
                lines.extend([f"read({n}) = {_when(e['at'])}", f"traversal_time_in_s({n}) = {e['took_s']:.3f}"])
            if e["length"] != length:
                length = e["length"]
                section(e["at"], length, e["initial"], target, e["rewards"], e["interval_s"])
    return "\r\n".join(lines[1:]) + "\r\n"


def save_vrd(file, target: Path, since: float, until: float, head: dict) -> list[Path]:
    """The .vrd files of the recording `target` (its name without an ending), if the 2D tunnel or the sparse noise was shown. Returns them."""
    shows, texts = shown(file, since, until), []
    if tunnels := [s for s in shows if s["kind"] == "tunnel_2d"]:
        texts.append(tunnel_text(tunnels, since, until, head).encode("utf-8"))
    texts += [read_bytes(s["file"]) for s in shows if s["kind"] == "sparse_noise"]
    out = []
    for k, text in enumerate(texts, 1):
        path = target.with_name(f"{target.name}.vrd" if k == 1 else f"{target.name}_{k}.vrd")
        with path.open("xb") as f:  # never over another one
            f.write(text)
        out.append(path)
    return out
