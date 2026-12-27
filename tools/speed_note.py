"""Keeps what tools/performance.py measured at a merge: the text of a comment on the pull request, and a line per value in a history.

    python tools/speed_note.py results.json --pull 123 --commit 1a2b3c4 --date 2026-12-24 --history folder --comment comment.md

Run by .github/workflows/speed-note.yml after each merge. The folder is the branch speed-history: history.csv with all values, and
README.md with tables of the last merges, made from it. Only changes are compared there: each run on GitHub gets another computer, so its
times say nothing about those of another run, but all versions of one run were measured on the same one.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import performance

FIELDS = ["date", "pull request", "commit", "fixed version", "measurement", "unit", "before", "now", "fixed"]
SHOWN = 50  # merges in the tables of README.md
HISTORY = "https://github.com/KellerLabFMI/pyRIS/tree/speed-history"


def comment(result: dict) -> str:
    best, fixed = result["values"], result["fixed"]
    slower, crept = performance.more(best, "old"), performance.more(best, "fixed")
    lines = [f"**Speed of this merge** against `master` before it ({result['before']}), with simulated devices. What is compared was measured on",
             "the same computer of GitHub.", "",
             performance.table(best, bool(fixed)), "",
             f"Much slower than before: {performance.names(slower)}. A person has reviewed it." if slower else "Nothing is much slower than before."]
    if crept:
        lines.append(f"**Much slower than the fixed version: {performance.names(crept)}.** Small losses have added up. Please look at it.")
    if fixed:
        lines.append(f"The fixed version is {fixed}; it stays the same over many merges.")
    return "\n".join([*lines, f"[All merges]({HISTORY})", ""])


def add(folder: Path, result: dict, pull: int, commit: str, date: str) -> None:
    """Adds this merge to the history. A second time for the same commit replaces the first."""
    path = folder / "history.csv"
    rows = []
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["commit"] != commit]
    for name, v in result["values"].items():
        what, unit = name.rsplit(", ", 1)
        numbers = {k: "" if v[of] is None else f"{v[of]:.4g}" for k, of in (("before", "old"), ("now", "new"), ("fixed", "fixed"))}
        rows.append({"date": date, "pull request": str(pull), "commit": commit, "fixed version": result["fixed"] or "", "measurement": what,
                     "unit": unit, **numbers})
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (folder / "README.md").write_text(readme(rows), encoding="utf-8")


def readme(rows: list[dict]) -> str:
    merges: dict = {}
    for r in rows:
        merges.setdefault(r["commit"], []).append(r)
    last = list(merges.values())[-SHOWN:][::-1]
    whats = list(dict.fromkeys(r["measurement"] for m in last for r in m))

    def cell(merge, what):
        r = next((r for r in merge if r["measurement"] == what), None)
        if r is None or not r["fixed"] or not r["now"]:
            return "–"
        fixed, now = float(r["fixed"]), float(r["now"])
        text = performance.change(fixed, now)
        return f"**{text}**" if performance.much_more(fixed, now, r["unit"]) else text
    lines = ["# Speed of pyRIS, merge by merge", "",
             "How much more time or memory each version of `master` needs than a fixed older version, measured in the same run on the same",
             "computer of GitHub, with simulated devices. A minus is less. Bold: more by over a quarter. A few percent up or down are noise,",
             "for Playback more. The newest merge is at the top. Merges with different fixed versions cannot be compared.", "",
             "Written by `tools/speed_note.py` after each merge. All values, also against the version just before: [history.csv](history.csv). Times",
             "of different merges cannot be compared, because each was measured on another computer."]
    units = {r["measurement"]: r["unit"] for m in last for r in m}
    for group in performance.GROUPS:
        those = [w for w in whats if performance.group(f"{w}, {units[w]}") == group]
        if not those:
            continue
        lines += ["", f"## {group}", "", "| " + " | ".join(["Merged", "Pull request", "Fixed version", *those]) + " |", "|---|---|---|" + "---:|" * len(those)]
        for m in last:
            cells = [m[0]["date"], "#" + m[0]["pull request"], m[0]["fixed version"] or "–", *(cell(m, w) for w in those)]
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("results", type=Path)
    p.add_argument("--pull", type=int, required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--history", type=Path, required=True)
    p.add_argument("--comment", type=Path, required=True)
    a = p.parse_args()
    result = json.loads(a.results.read_text(encoding="utf-8"))
    add(a.history, result, a.pull, a.commit[:7], a.date)
    a.comment.write_text(comment(result), encoding="utf-8")


if __name__ == "__main__":
    main()
