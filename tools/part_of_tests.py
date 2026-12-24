"""Runs one part of all tests, so that GitHub can run them on several computers at the same time (.github/workflows/tests.yml).

    uv run python tools/part_of_tests.py 2/4 -ra --durations=15    the second of four parts, the rest is for pytest

A test file is never divided. Each one, also a new one, belongs to exactly one part. At the end the seconds of each file are listed: if the
parts take very different times, correct SLOW with them.
"""

import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).parents[1]
SLOW = {  # seconds on GitHub's Windows computer, only for a better balance
    "test_twophoton_mouse": 202, "test_units_cameras": 134, "test_who_starts": 89, "test_fiber_engine": 87, "test_twophoton_engine": 81,
    "test_detach": 73, "test_ephys_safe": 57, "test_twophoton_parts": 55, "test_ephys_page": 53, "test_acquire_layout": 53,
    "test_borders": 52, "test_resources": 46, "test_twophoton_flip": 46, "test_pages_by_device": 44, "test_fiber_window": 40,
    "test_twophoton_opto": 37, "test_ephys_window": 34, "test_twophoton_psf": 30, "test_rig_options": 30, "test_without_images": 30,
    "test_camera_timed": 30, "test_file_limit": 29, "test_shutdown": 29, "test_startup": 28, "test_ephys": 28,
    "test_rois_and_locations": 28, "test_ephys_traces": 26, "test_second_review": 26, "test_reset_view": 25,
}
TEST_S = 0.7  # of a test in the other files


def files(root: Path = ROOT) -> list[Path]:
    """All that pytest would collect."""
    return sorted({*(root / "tests").rglob("test_*.py"), *(root / "tests").rglob("*_test.py")})


def seconds(file: Path) -> float:
    return SLOW.get(file.stem) or TEST_S * len(re.findall(r"^\s*def test_", file.read_text(encoding="utf-8"), re.M))


def parts(of: int, every: list[Path]) -> list[list[Path]]:
    """The slowest file first, always to the part that has least to do."""
    out, load = [[] for _ in range(of)], [0.0] * of
    for file in sorted(every, key=lambda f: (-seconds(f), f.name)):
        k = load.index(min(load))
        out[k].append(file)
        load[k] += seconds(file)
    return [sorted(p) for p in out]


def show_seconds(report: Path) -> None:
    took: dict[str, float] = {}
    for case in ET.parse(report).iter("testcase"):
        name = next((x for x in case.get("classname", "").split(".") if x.startswith("test_") or x.endswith("_test")), "?")
        took[name] = took.get(name, 0.0) + float(case.get("time", 0))
    print(f"\nSeconds per file, together {sum(took.values()):.0f}:")
    for name, s in sorted(took.items(), key=lambda x: -x[1]):
        print(f"{s:7.1f}  {name}")


def main(which: str, *more: str) -> int:
    part, of = (int(x) for x in which.split("/"))
    if not 1 <= part <= of:
        raise SystemExit(f"There is no part {part} of {of}.")
    every = files()
    mine = parts(of, every)[part - 1]
    if not mine:
        raise SystemExit(f"Part {part} of {of} has no tests: use fewer parts.")
    print(f"Part {part} of {of}: {len(mine)} of {len(every)} test files", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.xml"
        code = subprocess.run([sys.executable, "-X", "faulthandler", "-m", "pytest", *more, f"--junitxml={report}",
                               *(str(f.relative_to(ROOT)) for f in mine)], cwd=ROOT).returncode
        if report.exists():
            show_seconds(report)
    return code


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
