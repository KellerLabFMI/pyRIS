"""Spectra of fluorescent proteins and dyes from FPbase (https://www.fpbase.org, GraphQL API, no account needed).

Only asked when the user searches there. The list of what FPbase has is kept in a file, and so is every spectrum that
is added, so that nothing here is needed for a recording or on a computer without internet. No Qt here (engine rule).
What is sent: the question for the list, and the numbers of the chosen spectra; not what was typed.
"""

from __future__ import annotations

import csv
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .optics import WL, _resample

URL = "https://www.fpbase.org/graphql/"
SITE = "https://www.fpbase.org"
MAX_BYTES = 30_000_000
LIST_DAYS = 30  # the kept list is asked for again when it is older
KINDS = {"P": "Protein", "D": "Dye"}
# FPbase lists its few opsins among the dyes, without a mark
OPSIN = re.compile(r"opsin|chrimson|chrmine|chronos|reachr|cochr|gtacr|jaws|archt|nphr", re.IGNORECASE)


@dataclass
class Entry:
    """One protein in one state (for example with or without calcium), or one dye."""
    id: int
    kind: str  # P | D
    name: str
    state: str
    page: str
    ex: int  # number of the excitation (or absorption) spectrum
    em: int | None
    ex2p: int | None = None  # two-photon excitation, only of some

    @property
    def is_opsin(self) -> bool:
        return bool(OPSIN.search(self.name))

    @property
    def label(self) -> str:
        """Name in pyRIS; says where it is from, so that it is not taken for the built-in spectrum."""
        return f"{self.name} ({self.state + ', ' if self.state else ''}FPbase)"


def _ask(query: str, timeout_s: float = 20) -> dict:
    request = urllib.request.Request(URL, json.dumps({"query": query}).encode(),
                                     {"Content-Type": "application/json", "User-Agent": "spectrum-viewer"})
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as answer:
            raw = answer.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise ConnectionError(f"FPbase refused the request ({error.code}).") from error
    except OSError as error:  # no network, no such host, timeout
        raise ConnectionError(f"FPbase cannot be reached: {getattr(error, 'reason', error)}") from error
    try:
        data = json.loads(raw)["data"] if len(raw) <= MAX_BYTES else None
    except (ValueError, KeyError, TypeError):
        data = None
    if not isinstance(data, dict):
        raise ConnectionError("FPbase gave an answer that cannot be read.")
    return data


def _entries(spectra: list) -> list[Entry]:
    owners: dict = {}
    for s in spectra:
        o = s.get("owner")
        if o and s.get("category") in KINDS:
            _, found = owners.setdefault((s["category"], int(o["id"])), (o, {}))
            found.setdefault(s["subtype"], int(s["id"]))
    out = []
    for (kind, number), (o, found) in owners.items():
        ex, ex2p = found.get("EX", found.get("AB")), found.get("2P", found.get("A_2P"))
        if ex is None:
            continue
        slug = str(o.get("slug") or "")
        state = slug.partition("_")[2].replace("-", " ") if kind == "P" else ""
        name = str(o["name"])
        if state in ("default", name.lower().replace("-", " ")):
            state = ""
        page = f"{SITE}/protein/{o['url']}/" if kind == "P" and o.get("url") else SITE
        out.append(Entry(number, kind, name, state, page, ex, found.get("EM"), ex2p))
    return sorted(out, key=lambda e: (e.name.lower(), e.state))


def index(file: Path, fresh: bool = False) -> tuple[list[Entry], str]:
    """All proteins and dyes with an excitation spectrum, and a note if the list is an old one."""
    file, kept, age = Path(file), None, 0.0
    try:
        rows = json.loads(file.read_text(encoding="utf-8"))
        kept = [Entry(**e) for e in rows]
        age = (time.time() - file.stat().st_mtime) / 86400
        fresh = fresh or not all("ex2p" in e for e in rows)  # kept by a version that did not ask for two-photon spectra
    except (OSError, ValueError, TypeError):
        pass
    if kept and not fresh and age < LIST_DAYS:
        return kept, ""
    try:
        entries = _entries(_ask("{ spectra { id category subtype owner { id name slug url } } }").get("spectra") or [])
        if not entries:
            raise ConnectionError("FPbase gave an empty list.")
    except ConnectionError as error:
        if not kept:
            raise
        return kept, f"{error} This is the list from {age:.0f} days ago."
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps([asdict(e) for e in entries]), encoding="utf-8")
    return entries, ""


def search(entries: list[Entry], text: str) -> list[Entry]:
    """Every word has to be in the name or the state; names that start with the text come first."""
    text = text.lower().strip()
    words = text.split()
    hits = [e for e in entries if all(w in f"{e.name} {e.state}".lower() for w in words)] if words else []
    return sorted(hits, key=lambda e: (e.name.lower() != text, not e.name.lower().startswith(text), e.name.lower()))


def download(entry: Entry, folder: Path) -> Path:
    """Write the spectra of one entry as a CSV on the grid of the program. Returns the file."""
    wanted = {"ex": entry.ex, **({"em": entry.em} if entry.em else {}), **({"ex2p": entry.ex2p} if entry.ex2p else {})}
    got = _ask("{ " + " ".join(f"{k}: spectrum(id: {int(n)}) {{ data }}" for k, n in wanted.items()) + " }")
    curves = {}
    for k in wanted:
        try:
            points = np.array(got[k]["data"], float)
            curves[k] = _resample(points[:, 0], points[:, 1])
        except (KeyError, TypeError, ValueError, IndexError):
            if k == "ex2p":
                continue  # useful without it
            raise ValueError(f"FPbase has no usable {'excitation' if k == 'ex' else 'emission'} spectrum of "
                             f"{entry.name}.") from None
        if curves[k].max() <= 0 and k != "ex2p":
            raise ValueError(f"The spectrum of {entry.name} lies outside {WL[0]:.0f} to {WL[-1]:.0f} nm.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"fpbase_{entry.kind}{int(entry.id)}.csv"
    with open(file, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["wavelength", *("2p" if k == "ex2p" else k for k in curves)])
        for i, nm in enumerate(WL):
            w.writerow([f"{nm:.0f}", *(f"{c[i]:.5f}" for c in curves.values())])
    return file
