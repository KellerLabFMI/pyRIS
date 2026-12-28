"""For the installer (.github/workflows/installer.yml):

    python packaging/prepare.py --leave-out       options for uv sync, for the packages that are not handed on with pyRIS
    python packaging/prepare.py 0.1.0rc1          puts what else belongs to pyRIS beside the packed program in dist/pyRIS
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist" / "pyRIS"
BESIDE = ("rigs", "devices", "models", "quests", "tools", "src", "labstyle", "LICENSE")  # read or run as files. src: also by programs that train networks
AS_SHIPPED = ("rigs", "devices")  # twice, so that an update sees which of them were changed on the computer
TAGS = ("cp312-win_amd64", "none-win_amd64", "none-any")  # of files that run there
VERSION = r"\d+\.\d+\.\d+((a|b|rc)\d+)?"


def _choices() -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from pyris.engine.added import CHOICES
    return CHOICES


def not_shipped() -> set[str]:
    return {p for _, packages in _choices().values() for p in packages}


def to_add() -> dict:
    """{package: {url, sha256, size}} as in uv.lock."""
    lock = {p["name"]: p for p in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
    out = {}
    for name in sorted(not_shipped()):
        fits = [w for w in lock[name]["wheels"] if any(w["url"].endswith(f"{t}.whl") for t in TAGS)]
        if len(fits) != 1:
            raise SystemExit(f"{name}: {len(fits)} files in uv.lock fit Windows and Python 3.12, not one.")
        out[name] = {"url": fits[0]["url"], "sha256": fits[0]["hash"].removeprefix("sha256:"), "size": fits[0]["size"]}
    return out


def beside(version: str) -> None:
    if not re.fullmatch(VERSION, version):
        raise SystemExit(f"{version} is no version such as 0.1.0 or 0.1.0rc1.")
    files = subprocess.run(["git", "ls-files", "-z", *BESIDE], cwd=ROOT, check=True, capture_output=True, encoding="utf-8").stdout.split("\0")
    for name in filter(None, files):
        for to in (OUT / name, *([OUT / "shipped" / name] if name.split("/")[0] in AS_SHIPPED else [])):
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, to)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    (OUT / "version.txt").write_text(f"{version} {commit[:10]}\n", encoding="utf-8")
    (OUT / "packages").mkdir(exist_ok=True)
    (OUT / "packages" / "list.json").write_text(json.dumps(to_add(), indent=1), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "--leave-out":
        print(" ".join(f"--no-install-package {p}" for p in sorted(not_shipped())))
    else:
        beside(sys.argv[1])
