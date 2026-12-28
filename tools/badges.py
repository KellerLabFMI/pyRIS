"""Draws the badges of the README, all in one look and without an outside service.

    python tools/badges.py

writes those that change only with the repository into docs/badges. Test coverage and the result of the tests change every night:
tools/coverage_note.py draws them into the branch coverage.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "docs" / "badges"
VIOLET, GREEN, YELLOW, RED = "#5b4a9e", "#1a7f37", "#e3b341", "#b3261e"
WIDTHS = {**dict.fromkeys("ijl.,|:;'!I ", 4), **dict.fromkeys("frt()-/", 5), **dict.fromkeys("mwMW%", 11), **dict.fromkeys("ABCDGHNOQRUVXZ+=<>", 8)}


def width(text: str) -> int:
    """About as wide as Verdana at 11 px. The picture asks for just this width, so another font fits too."""
    return sum(WIDTHS.get(c, 7) for c in text)


def badge(label: str, value: str, color: str = VIOLET) -> str:
    left, right = width(label) + 12, width(value) + 12
    all_ = left + right
    dark = ' fill="#1f2328"' if color == YELLOW else ""  # white cannot be read on it
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{all_}" height="20" role="img" aria-label={quoteattr(f"{label}: {value}")}>'
            f'<rect width="{all_}" height="20" rx="3" fill="#555"/><path d="M{left} 0h{right - 3}a3 3 0 0 1 3 3v14a3 3 0 0 1-3 3H{left}z" fill="{color}"/>'
            '<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
            f'<text x="6" y="14" textLength="{left - 12}" lengthAdjust="spacingAndGlyphs">{escape(label)}</text>'
            f'<text x="{left + 6}" y="14" textLength="{right - 12}" lengthAdjust="spacingAndGlyphs"{dark}>{escape(value)}</text></g></svg>\n')


def fixed() -> dict[str, str]:
    """File name and picture of each badge in docs/badges. Licence and Python version are read from pyproject.toml."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    python = re.fullmatch(r">=(3\.\d+),<3\.\d+", project["requires-python"])[1]
    return {"license.svg": badge("license", project["license"].removesuffix("-only")),
            "python.svg": badge("python", python),
            "platform.svg": badge("platform", "Windows | Linux (simulated devices)"),
            "nwb.svg": badge("NWB", "reads and writes"),
            "documentation.svg": badge("documentation", "read"),
            "bonsai.svg": badge("Bonsai", "live exchange"),
            # only formats that were tried with real files
            "ephys.svg": badge("ephys", "Open Ephys format"),
            "images.svg": badge("opens images", "Bruker | CZI | ND2 | OIF | TIFF"),
            "opens_ephys.svg": badge("opens ephys", "SpikeGLX | Open Ephys | Intan | Axon"),
            "flim.svg": badge("opens FLIM", "PTU | SDT | FLIM"),
            "people.svg": badge("opens recordings of people", "NIfTI | EDF | BrainVision")}


def main() -> None:
    FOLDER.mkdir(exist_ok=True)
    for name, picture in fixed().items():
        (FOLDER / name).write_text(picture, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
