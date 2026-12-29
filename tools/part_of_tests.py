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
    "test_quests_page": 304, "test_twophoton_mouse": 259, "test_detach_everywhere": 178, "test_focus_finder": 173, "test_twophoton_stack3d": 171,
    "test_behaviour": 162, "test_hover_texts": 154, "test_viewer_window": 145, "test_mixed_setups": 129, "test_who_starts": 124,
    "test_units_cameras": 109, "test_third_review_windows": 107, "test_twophoton_engine": 103, "test_detach": 102, "test_ephys_window": 96,
    "test_fiber_laser_light": 94, "test_coregister": 92, "test_fiber_engine": 91, "test_flim": 91, "test_ephys_files": 84, "test_twophoton_tour": 81,
    "test_one_beam_windows": 72, "test_borders": 71, "test_backup": 70, "test_twophoton_cells": 70, "test_users": 63, "test_pixel_size_by_stage": 62,
    "test_behaviour_page": 61, "test_quests_vr": 60, "test_keller_setups": 59, "test_recorder_alone": 59, "test_ephys_page": 57,
    "test_ephys_safe": 57, "test_vr_page": 57, "test_vrcontrol": 57, "test_psf_guess": 56, "test_small_screen": 55, "test_human_sources": 54,
    "test_widefield_engine": 54, "test_acquire_layout": 53, "test_nwbtypes": 53, "test_reset_view": 52, "test_second_review": 52,
    "test_manipulator": 51, "test_share_dialog": 50, "test_startup": 50, "test_hologram": 48, "test_pages_by_device": 46, "test_sensory_page": 46,
    "test_slm": 46, "test_fiber_window": 45, "test_ephys_units": 44, "test_resources": 44, "test_quests_making": 43, "test_setupzip": 43,
    "test_triggers": 43, "test_twophoton_flip": 43, "test_fret_frap_windows": 41, "test_no_stack_id": 41, "test_without_images": 41, "test_rays": 39,
    "test_camera_timed": 38, "test_licks": 38, "test_miniscope_window": 38, "test_newrig": 38, "test_place_window": 38, "test_twophoton_opto": 35,
    "test_device_choice": 34, "test_nwb": 34, "test_rig_options": 34, "test_twophoton_parts": 34, "test_file_limit": 33, "test_linked": 33,
    "test_alone": 32, "test_all_pages": 31, "test_confocal": 31, "test_electrodes": 31, "test_framelog": 31, "test_patch_safe": 31,
    "test_live_values": 30, "test_stage_does_not_move": 30, "test_electrical_recording": 29, "test_fibers_panel": 29, "test_human": 29,
    "test_miniscope_camera": 29, "test_twophoton_lines": 29, "test_auxrec_window": 28, "test_ephys_kinds": 28, "test_quests_own": 28,
    "test_rois_and_locations": 28, "test_saved_channels": 28, "test_bonsai": 27, "test_ephys": 27, "test_ephys_images": 27, "test_human_windows": 27,
    "test_registration": 27, "test_twophoton_psf": 27, "test_behaviour_window": 26, "test_spikes": 26, "test_ephys_view": 25, "test_one_failure": 25,
    "test_shutdown": 25, "test_stim": 25, "test_ephys_traces": 24, "test_saved_lifetimes": 24, "test_short_texts": 24, "test_quests_parcel": 23,
    "test_rig_dialog": 23, "test_third_review": 23, "test_auxrec": 22, "test_infer_scale": 22, "test_lab_signing": 22, "test_more_cameras": 22,
    "test_ephys_filters": 21, "test_manipulator_ump": 21, "test_shared_panels": 21, "test_twophoton_faults": 21,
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
