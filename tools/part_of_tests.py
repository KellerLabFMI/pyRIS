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
    "test_twophoton_stack3d": 244, "test_quests_page": 214, "test_twophoton_mouse": 201, "test_detach_everywhere": 157, "test_who_starts": 120,
    "test_mixed_setups": 111, "test_detach": 102, "test_twophoton_engine": 101, "test_fiber_laser_light": 93, "test_behaviour": 91,
    "test_fiber_engine": 91, "test_units_cameras": 84, "test_ephys_files": 83, "test_resources": 81, "test_twophoton_cells": 80,
    "test_twophoton_flip": 80, "test_ephys_window": 78, "test_fiber_window": 70, "test_viewer_window": 66, "test_psf_guess": 63, "test_borders": 60,
    "test_pixel_size_by_stage": 58, "test_ephys_safe": 57, "test_widefield_engine": 55, "test_behaviour_page": 54, "test_quests_vr": 53,
    "test_ephys_page": 51, "test_fibers_panel": 49, "test_hologram": 49, "test_acquire_layout": 47, "test_startup": 47, "test_ephys_units": 45,
    "test_manipulator": 43, "test_twophoton_parts": 41, "test_vr_page": 40, "test_no_stack_id": 39, "test_all_pages": 37, "test_pages_by_device": 37,
    "test_quests_making": 37, "test_triggers": 37, "test_camera_timed": 36, "test_shutdown": 36, "test_small_screen": 36, "test_vrcontrol": 35,
    "test_alone": 34, "test_linked": 34, "test_live_values": 34, "test_second_review": 34, "test_twophoton_psf": 34, "test_sensory_page": 33,
    "test_twophoton_opto": 33, "test_without_images": 33, "test_behaviour_window": 32, "test_licks": 32, "test_rig_options": 32, "test_file_limit":
    31, "test_patch_safe": 31, "test_rois_and_locations": 30, "test_shared_panels": 29, "test_electrodes": 28, "test_rays": 28, "test_ephys_traces":
    27, "test_reset_view": 27, "test_ephys_images": 26, "test_electrical_recording": 25, "test_ephys": 25, "test_registration": 25,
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
