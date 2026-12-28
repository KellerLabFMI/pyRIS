"""Which files belong to a recording, how each of them is lined up with it, and what is shown of them. No Qt; the files are never changed.

What the user chooses is kept in together.json beside the other choices of the data viewer (viewing.py), under the path of the recording, or its name if pyRIS made it:

    {"files": [{"path": ..., "how": ..., ...}, ...]}

  how      pulses    the scanner has given a pulse for each volume, and the EEG has them as markers: `marker`, empty: found by their distance
           event     the first `marker` of the file is at `at_s` of the recording
           images    videos: each `marker` of an EEG, or pulse at another input, is one image of the camera
           hand      the first sample, or image, is at `at_s`
  scanner, heart     these artefacts are taken out of the EEG
  bands              [{"low", "high", "electrodes"}]: their power is a signal of its own
  how      result    cells or units that another program has found (engine/results.py): they have the times of the images, or of the raw data
  video, fps         of a result of DeepLabCut; fps 0: as the video says

A recording that nobody has chosen anything for has the files that BIDS names alike, and results of DeepLabCut that begin with its name.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import numpy as np

from .. import formats, viewing
from ..savefile import write_text
from ..stim.rows import Row

FILE = "together.json"
HOW = ("pulses", "event", "images", "hand")
CLOCKS = 2e-3  # the clocks of two devices differ by less than this share
SCANNER = re.compile(r"R\s?128|T\s{0,2}1$|TR\b|volume|scan ?start|\bmri\b|pulse", re.I)
EEG_ENDINGS = (".vhdr", ".edf", ".bdf", ".gdf", ".set", ".cnt", ".fif", ".nxe", ".lay")
EVENTS_OF = re.compile(r"_(bold|eeg)\.", re.I)  # BIDS
IMAGES = re.compile(r"_bold(\.nii(\.gz)?|\.img|\.hdr|\.mgz|\.mnc|\.par|\.head)$", re.I)


def key_of(base: str, folders) -> str:
    """Of files of other programs the path; what pyRIS recorded has a name that is there only once."""
    return next((str(Path(f) / base) for f in folders if Path(base).suffix and (Path(f) / base).is_file()), base)


def file_of(cfg: dict) -> Path:
    return viewing.file_of(cfg).with_name(FILE)


def _all(cfg: dict) -> dict:
    try:
        known = json.loads(file_of(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return known if isinstance(known, dict) else {}


def items(cfg: dict | None, key: str, more=()) -> list[dict]:
    """What was chosen for this recording, or what is beside it. more: results that were found for it (results.py)."""
    known = _all(cfg).get(key) if cfg is not None else None
    if isinstance(known, dict) and isinstance(known.get("files"), list):
        return [i for i in known["files"] if isinstance(i, dict) and isinstance(i.get("path"), str)]
    return [*beside(key), *more]


def keep(cfg: dict, key: str, files: list[dict]) -> None:
    """OSError if it cannot be written."""
    file, known = file_of(cfg), _all(cfg)
    known[key] = {"files": files}
    file.parent.mkdir(parents=True, exist_ok=True)
    write_text(file, json.dumps(known, indent=1, ensure_ascii=False))


def beside(key: str) -> list[dict]:
    path = Path(key)
    if len(path.parts) < 2 or not path.is_file():
        return []
    out = []
    if m := IMAGES.search(path.name):
        stem = re.sub(r"_(echo|dir|acq|space|desc|part|res)-[^_]+", "", path.name[:m.start()])
        for folder in dict.fromkeys((path.parent, path.parent.with_name("eeg"))):
            for ending in EEG_ENDINGS:
                if (p := folder / f"{stem}_eeg{ending}").is_file():
                    out.append({"path": str(p), "how": "pulses"})
    from .pose import is_result
    for p in sorted(path.parent.glob(f"{_escaped(path.name.split('.')[0])}*DLC*")):
        if p.suffix.lower() in (".h5", ".csv") and is_result(p) and not any(Path(i["path"]).stem == p.stem for i in out):
            out.append({"path": str(p), "how": "hand", "at_s": 0.0})
    return out


def events_beside(key: str) -> list[Row]:
    """What the person was shown or did, from the table that BIDS puts beside the images or the EEG (_events.tsv), or once for all persons in a folder above. Its times
    count from the first volume or sample."""
    path = Path(key)
    if not (m := EVENTS_OF.search(path.name)) or not path.is_file():
        return []
    stem = re.sub(r"_(echo|part|space|desc|res)-[^_]+", "", path.name[:m.start()])
    names = [f"{stem}_events.tsv"] + [f"{t[0]}_events.tsv" for t in [re.search(r"task-[^_]+", stem)] if t]
    folders = [path.parent, *path.parent.parents[:3]]  # person, session, kind of file
    table = next((p for f in folders for n in names if (p := f / n).is_file()), None)
    if table is None:
        return []
    out: dict[str, list] = {}
    with open(table, encoding="utf-8-sig", newline="") as f:
        for line in csv.DictReader(f, delimiter="\t"):
            try:
                on = float(line["onset"])
            except (KeyError, TypeError, ValueError):  # n/a
                continue
            try:
                long = max(0.0, float(line.get("duration") or 0))
            except ValueError:
                long = 0.0
            name = next((v for k in ("trial_type", "value") if (v := line.get(k)) and v != "n/a"), "event")
            out.setdefault(name, []).append((on, on + long))
    return [Row(name, *np.array(sorted(v)).T) for name, v in out.items() if np.isfinite(np.array(v)).all()]


def _escaped(name: str) -> str:
    return re.sub(r"([\[*?])", r"[\1]", name)


# ------------------------------------------------------------------ lining up
def pulses_of(markers: dict[str, np.ndarray], tr: float, volumes: int, name: str = "") -> tuple[str, np.ndarray] | None:
    """(name, s of each volume) of the marker that comes with every volume. A marker for each slice is taken too: the first of each volume counts."""
    best = None
    for n, at in markers.items():
        if name and n != name or len(at) < 5:
            continue
        at = np.sort(np.asarray(at, float))
        step = float(np.median(np.diff(at)))
        if step <= 0:
            continue
        each = round(tr / step) if tr else 1
        if each < 1 or tr and abs(each * step / tr - 1) > max(CLOCKS, 0.001 / tr):
            continue
        if each > 1 and abs(len(at) / each - volumes) > 0.2 * volumes:
            continue
        score = (bool(SCANNER.search(n)), -abs(len(at) / each - volumes))
        if best is None or score > best[0]:
            best = score, n, at[::each]
    return best[1:] if best else None


def by_pulses(source, tr: float, volumes: int, marker: str = "") -> np.ndarray | None:
    """Puts an EEG to the images of the scanner. Returns the pulses that belong to them, s from its first sample; None: there are none."""
    found = pulses_of(source.markers, tr, volumes, marker)
    if found is None:
        source.put(0.0, 1.0, "Not lined up: it has no marker that comes with every volume. Its first sample is at 0 s", False)
        return None
    name, at = found
    more = len(at) - volumes
    used = at[:volumes]
    k = np.rint((used - used[0]) / tr) if tr else np.arange(len(used))
    slope, begin = np.polyfit(k, used, 1)
    stretch = tr / slope if tr else 1.0
    off = float(np.abs(begin + slope * k - used).max())
    words = f"Lined up by {len(used)} scanner pulses ({name}), which fit to {1000 * off:.1f} ms"
    exact = more == 0
    if more > 0:
        words += (f". There are {more} pulses more than volumes: the first one is taken for the first volume. If the file leaves out volumes at the beginning, "
                  "choose By hand")
    elif more < 0:
        words += f". {-more} volumes have no pulse: the first pulse is taken for the first volume"
    source.put(-begin * stretch, stretch, words, exact)
    return used


def sources(files: list[dict], there: list, tr: float = 0.0, volumes: int = 0, folders=(), wait=lambda: None) -> tuple[list, list[str]]:
    """(the sources of these items(), what is wrong). there: those that it has itself; an EEG among them is cleaned as chosen.
    tr, volumes: of the images of a scanner, 0: there are none."""
    from .eeg import Bands, Eeg
    out, problems, poses = [], [], []
    for item in files:
        path = Path(item["path"])
        try:
            if formats.KINDS.get(path.suffix.lower(), ("", ""))[1] == "human_eeg":
                own = next((s for s in there if isinstance(s, Eeg) and s.path == path), None)
                source, pulses = own or Eeg(path), None
                if own is None:
                    pulses = _put(source, item, tr, volumes)
                    out.append(source)
                if item.get("scanner") or item.get("heart"):
                    if item.get("scanner") and pulses is None:
                        found = pulses_of(source.markers, tr, volumes or 1, "" if item.get("how") == "event" else str(item.get("marker") or ""))
                        pulses = found[1] if found and (tr or SCANNER.search(found[0])) else None
                        if pulses is None:
                            problems.append(f"{path.name}: it has no scanner pulses, so the scanner artefact stays")
                    try:
                        source.clean(pulses if item.get("scanner") else None, bool(item.get("heart")), wait)
                    except ValueError as error:
                        problems.append(f"{path.name}: {error}")
                    if source.done:
                        source.words += "; " + "; ".join(source.done)
                if item.get("bands"):
                    out.append(Bands(source, item["bands"]))
            else:
                poses.append(item)
        except (OSError, ValueError, KeyError) as error:
            problems.append(f"{path.name} cannot be shown: {error}")
    from .pose import Pose
    for item in poses:
        try:
            pose = Pose(item["path"], item.get("video") or None, float(item.get("fps") or 0))
            if item.get("how") == "images":
                rows = [r.on for s in (*there, *out) if not isinstance(s, Pose) for r in s.events(folders) if r.name == item.get("marker")]
                if not rows:
                    raise ValueError(f"no signal has the marker {item.get('marker')}")
                pose.put_images(rows[0], str(item["marker"]))
            else:
                pose.put(float(item.get("at_s") or 0.0))
            out.append(pose)
        except (OSError, ValueError, KeyError) as error:
            problems.append(f"{Path(item['path']).name} cannot be shown: {error}")
    return out, problems


def _put(source, item: dict, tr: float, volumes: int):
    how, at = item.get("how"), float(item.get("at_s") or 0.0)
    if how == "pulses" and volumes:
        return by_pulses(source, tr, volumes, str(item.get("marker") or ""))
    if how == "event":
        moments = source.markers.get(str(item.get("marker")))
        if moments is None or not len(moments):
            raise ValueError(f"it has no marker {item.get('marker')}")
        source.put(at - float(moments[0]), 1.0, f"Lined up by its first {item['marker']}, at {at:.3f} s", True)
    elif how == "pulses":
        source.put(0.0, 1.0, "Not lined up: the recording is not of a scanner. Its first sample is at 0 s", False)
    else:
        source.put(at, 1.0, f"Lined up by hand: its first sample is at {at:.3f} s", True)
    return None
