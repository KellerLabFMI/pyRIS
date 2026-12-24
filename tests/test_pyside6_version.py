"""PySide6 stays below 6.8. Reads only pyproject.toml and uv.lock, so it needs neither Windows nor Qt."""

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).parents[1]
LIMIT = Version("6.8")
WHY = ("PySide6 and shiboken6 must stay below 6.8: from 6.8 on, Qt needs SetThreadDescription in kernel32.dll, which Windows Server 2016 "
       "does not have, so pyRIS would not start on the PC of rig 4. Do not change this test to get a merge, also not for a security update: "
       "ask the user. The limit can go when no setup runs Windows Server 2016 any more.")


def _is_qt(name: str) -> bool:
    return re.sub(r"[-_.]+", "-", name).lower().startswith(("pyside6", "shiboken6"))


def _requirements(project: dict) -> list[Requirement]:
    lists = [project["project"]["dependencies"], *project["project"].get("optional-dependencies", {}).values(),
             *project.get("dependency-groups", {}).values()]
    return [Requirement(r) for some in lists for r in some if isinstance(r, str)]  # a group can also include another one


def _too_new_allowed(requirements) -> list[str]:
    later = ["6.8", "6.8.0.2", "6.9", "6.10.1", "6.11", "7", "99"]
    return [str(r) for r in requirements if _is_qt(r.name) and (r.url or not r.specifier or any(r.specifier.contains(v) for v in later))]


def _too_new_locked(lock: dict) -> list[str]:
    return [f"{p['name']} {p['version']}" for p in lock["package"] if _is_qt(p["name"]) and Version(p["version"]) >= LIMIT]


def test_pyproject_allows_no_newer_pyside6():
    requirements = _requirements(tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8")))
    assert any(_is_qt(r.name) for r in requirements), "PySide6 is not in pyproject.toml any more. " + WHY
    assert not (bad := _too_new_allowed(requirements)), f"pyproject.toml allows {bad}. {WHY}"


def test_lock_file_has_no_newer_pyside6():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    assert {"pyside6-essentials", "shiboken6"} <= {p["name"] for p in lock["package"]}, "PySide6 is not in uv.lock any more. " + WHY
    assert not (bad := _too_new_locked(lock)), f"uv.lock has {bad}. {WHY}"


def test_what_is_too_new():
    allowed = ["pyside6-essentials>=6.7.3,<6.8", "PySide6==6.7.3", "numpy"]
    refused = ["pyside6-essentials>=6.7.3", "PySide6_Addons>=6.7.3,<6.9", "shiboken6==6.10.1", "pyside6"]
    assert _too_new_allowed(map(Requirement, allowed + refused)) == [str(Requirement(r)) for r in refused]
    locked = [("pyside6-essentials", "6.7.3"), ("shiboken6", "6.8.0"), ("pyside6-addons", "6.10.1"), ("numpy", "9.0")]
    assert _too_new_locked({"package": [{"name": n, "version": v} for n, v in locked]}) == ["shiboken6 6.8.0", "pyside6-addons 6.10.1"]
