"""Nothing of others comes into pyRIS unseen: where each file that is no text comes from, and that the licences of others are handed on with it."""

import fnmatch
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
# Whoever adds a file that is no text says here where it comes from and why it may be in pyRIS (GPL-3.0-only)
ORIGIN = {
    "keller-lab-setups/brain-map/regions_*.csv": "the usual imaging places of the lab",
    "labstyle/fonts/JetBrainsMono-*.ttf": "The JetBrains Mono Project Authors, OFL 1.1: NOTICE-JetBrainsMono.txt",
    "labstyle/fonts/SourceSans3-*.ttf": "Adobe, OFL 1.1: LICENSE-SourceSans3.md",
    "models/behaviour/*.onnx": "trained by the lab from nothing, with its own images (docs/body-tracking.md)",
    "models/widefield/cortex_grid.onnx": "trained by the lab with its own recordings, from weights of timm, Apache 2.0: LICENSE-ResNet18.txt",
    "quests/*/first-images/*.npz": "recordings of the lab",
    "src/pyris/engine/behaviour/example.onnx": "written by tools/deeplabcut/example_model.py, not trained",
    "src/pyris/engine/vr/calibration.npz": "drawn by tools/calibration_image.py",
    "src/pyris/engine/vr/patterns.npz": "pictures of the lab's older stimulus programs",
    "src/pyris/gui/logo/pyris.ico": "the logo of pyRIS",
    "tests/data/vr_present_*.npz": "drawn by the lab's older stimulus programs",
    "tests/data/*_small.*": "networks trained with drawings that the tests make",
    "tests/data/depth_above_and_below.onnx": "made for the tests, not trained",
    "tests/pupil_points.onnx": "written by tests/pupil_points.py, not trained",
    "docs/screenshots/*.png": "pictures of pyRIS with simulated data",
}
KINDS = (".ttf", ".otf", ".woff", ".woff2", ".onnx", ".pt", ".pth", ".h5", ".npz", ".npy", ".mat", ".csv", ".ico", ".png", ".jpg", ".gif", ".tif", ".tiff", ".wav", ".mp4", ".avi",
         ".dll", ".so", ".dylib", ".exe", ".lib", ".jar", ".zip", ".whl", ".lvbitx", ".bit", ".pdf")


def tracked() -> list[str]:
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if files.returncode:
        pytest.skip("not a git checkout")
    return files.stdout.splitlines()


def test_origin_of_files_that_are_no_text():
    unknown = [f for f in tracked() if f.lower().endswith(KINDS) and not any(fnmatch.fnmatch(f, k) for k in ORIGIN)]
    assert not unknown, f"Where do these come from, and what is their licence? Add them to ORIGIN: {unknown}"


def test_licences_of_others_are_handed_on():
    kept = {p.resolve() for pattern in tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["license-files"] for p in ROOT.glob(pattern)}
    lost = [f for f in tracked() if Path(f).name.startswith(("LICENSE", "NOTICE")) and (ROOT / f).resolve() not in kept]
    assert not lost, f"license-files in pyproject.toml leaves out {lost}"
