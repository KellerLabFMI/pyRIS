"""Draws the badge of the nightly security check, and writes down the last night in which it finished (.github/security_note.sh).

It knows only whether the check ran. What the check found is not public and must never get in here.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from badges import GREEN, YELLOW, badge


def write(folder: Path, commit: str, date: str, failed: bool) -> None:
    value, color = ("last check did not finish", YELLOW) if failed else ("checked every night", GREEN)
    (folder / "security.svg").write_text(badge("security", value, color), encoding="utf-8", newline="\n")
    if not failed:
        (folder / "security.md").write_text(
            f"# Security check of pyRIS\n\nLast finished on {date}, for {commit[:7]} of `master`.\n\nWhat is checked, and how to report a problem: "
            "[SECURITY.md](https://github.com/KellerLabFMI/pyRIS/blob/master/SECURITY.md)\n", encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--date", required=True)
    parser.add_argument("--failed", action="store_true")
    a = parser.parse_args()
    write(a.folder, a.commit, a.date, a.failed)


if __name__ == "__main__":
    main()
