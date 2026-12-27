"""The names after `uv sync --extra`: each is in the tables for the user, and nothing in the repository uses one that does not exist or is old."""

import re
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
FUNCTIONS = {"behaviour-camera", "find-cells-spines", "vr-screen"}  # named after what they do; all others after a device
OLD = {"hardware", "photometrics", "cameras", "twophoton", "behaviour", "xdaq", "vrcontrol", "vr", "spines"}  # work, but are not to be used

EXTRAS = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
NOW = set(EXTRAS) - OLD


def test_a_device_is_named_after_its_kind_and_maker():
    kinds = {p.name for p in (ROOT / "src/pyris/drivers").iterdir() if p.is_dir()}
    wrong = [name for name in NOW - FUNCTIONS if not any(name.startswith(kind.replace("_", "-") + "-") for kind in kinds)]
    assert not wrong, f"{wrong}: call an extra <kind>-<maker or model>, the kind as its folder in src/pyris/drivers/, or add it to FUNCTIONS here."


@pytest.mark.parametrize("page", ["README.md", "docs/setups-and-devices.md"])
def test_every_name_is_in_the_tables(page):
    rows = [line for line in (ROOT / page).read_text(encoding="utf-8").splitlines() if line.lstrip().startswith("|")]
    listed = {name for row in rows for name in re.findall(r"uv sync --extra ([\w-]+)", row)}
    assert listed == NOW, f"{page}: missing {sorted(NOW - listed)}, not in pyproject.toml or old {sorted(listed - NOW)}"


def test_old_names_install_the_new_ones():
    """The computers of the lab were installed with them."""
    for name in OLD:
        (package,) = EXTRAS[name]
        parts = re.fullmatch(r"pyris\[(.+)\]", package)[1].split(",")
        assert set(parts) <= NOW, name


def test_nothing_uses_another_name():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if files.returncode:
        pytest.skip("not a git checkout")
    wrong = []
    for file in files.stdout.splitlines():
        path = ROOT / file
        if path.suffix not in (".md", ".py", ".toml", ".yaml", ".yml") or not path.is_file():
            continue
        for name in re.findall(r"--extra[ =]([a-z][\w-]*)", path.read_text(encoding="utf-8")):
            if name not in NOW:
                wrong.append(f"{file}: --extra {name}")
    assert not wrong, f"{wrong}. The names are in pyproject.toml, under optional-dependencies."
