"""Keeps how much of pyRIS the tests ran: a table per folder, a line per night in a history, and the picture in the README.

    coverage json -o coverage.json
    python tools/coverage_note.py coverage.json --commit 1a2b3c4 --date 2026-12-27 --history folder

Run by .github/workflows/coverage.yml every night. The folder is the branch coverage. With --failed the table says that not all tests passed.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path, PurePosixPath

FIELDS = ["date", "commit", "folder", "lines", "covered", "tests"]
ALL = "all"
SHOWN = 30  # nights in the table of README.md
FILES = 20  # files with most lines that no test runs


def percent(covered: int, lines: int) -> float:
    """Rounded down, so that 100 means every line."""
    return int(1000 * covered / lines) / 10 if lines else 100.0


def folder_of(path: str) -> str:
    """engine/ephys for src/pyris/engine/ephys/host.py; of the drivers, only drivers: each has a folder of its own."""
    inside = PurePosixPath(path.replace("\\", "/").split("src/pyris/", 1)[-1]).parent.parts
    return "/".join(inside[:1] if inside[:1] == ("drivers",) else inside[:2]) or "pyris"


def per_folder(report: dict) -> dict[str, tuple[int, int]]:
    """Lines and covered lines of each folder, and of all."""
    out: dict[str, tuple[int, int]] = {ALL: (0, 0)}
    for path, file in report["files"].items():
        s = file["summary"]
        for name in (ALL, folder_of(path)):
            lines, covered = out.get(name, (0, 0))
            out[name] = lines + s["num_statements"], covered + s["covered_lines"]
    return {ALL: out.pop(ALL), **dict(sorted(out.items()))}


def add(folder: Path, report: dict, commit: str, date: str, failed: bool) -> None:
    """Adds this night to the history. A second time for the same commit replaces the first."""
    path = folder / "history.csv"
    rows = []
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["commit"] != commit]
    folders = per_folder(report)
    rows += [{"date": date, "commit": commit, "folder": name, "lines": str(lines), "covered": str(covered), "tests": "failed" if failed else "passed"}
             for name, (lines, covered) in folders.items()]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (folder / "README.md").write_text(readme(folders, report, rows, commit, date, failed), encoding="utf-8")
    lines, covered = folders[ALL]
    (folder / "coverage.svg").write_text(picture(percent(covered, lines)), encoding="utf-8")


def readme(folders: dict, report: dict, rows: list[dict], commit: str, date: str, failed: bool) -> str:
    lines, covered = folders[ALL]
    out = ["# Test coverage of pyRIS", "", f"**The tests run {percent(covered, lines):.1f} % of the code** ({covered:,} of {lines:,} lines), "
           f"measured on {date} for {commit[:7]} of `master`, on Windows and Linux together, with simulated devices.", ""]
    if failed:
        out += ["**Not all tests passed or finished in this run, so the true value may be higher.**", ""]
    out += ["A covered line was run by a test. That does not mean that its result was checked. The drivers of real devices cannot be tested without",
            "the devices. Processes that a test kills cannot write down what they ran.", "", "| Folder | Lines | Covered |", "|---|---:|---:|"]
    out += [f"| {name} | {n:,} | {percent(c, n):.1f} % |" for name, (n, c) in folders.items() if name != ALL and n]
    files = sorted(report["files"].items(), key=lambda x: (-x[1]["summary"]["missing_lines"], x[0]))[:FILES]
    out += ["", "## Files with most lines that no test runs", "", "| File | Lines not run | Covered |", "|---|---:|---:|"]
    out += [f"| {path.replace(chr(92), '/').split('src/pyris/', 1)[-1]} | {s['missing_lines']:,} | {percent(s['covered_lines'], s['num_statements']):.1f} % |"
            for path, s in ((p, f["summary"]) for p, f in files) if s["missing_lines"]]
    out += ["", "## Night by night", "", "| Date | Commit | Covered | Tests |", "|---|---|---:|---|"]
    out += [f"| {r['date']} | {r['commit'][:7]} | {percent(int(r['covered']), int(r['lines'])):.1f} % | {r['tests']} |"
            for r in [r for r in rows if r["folder"] == ALL][-SHOWN:][::-1]]
    out += ["", "Written by `tools/coverage_note.py`. All values: [history.csv](history.csv).", ""]
    return "\n".join(out)


def picture(value: float) -> str:
    text = f"{int(value)} %"
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="138" height="20" role="img" aria-label="test coverage: ' + text + '">'
            '<rect width="138" height="20" rx="3" fill="#555"/><path d="M96 0h39a3 3 0 0 1 3 3v14a3 3 0 0 1-3 3H96z" fill="#5b4a9e"/>'
            '<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
            f'<text x="48" y="14">test coverage</text><text x="117" y="14">{text}</text></g></svg>\n')


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("report", type=Path)
    p.add_argument("--commit", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--history", type=Path, required=True)
    p.add_argument("--failed", action="store_true")
    a = p.parse_args()
    add(a.history, json.loads(a.report.read_text(encoding="utf-8")), a.commit, a.date, a.failed)


if __name__ == "__main__":
    main()
