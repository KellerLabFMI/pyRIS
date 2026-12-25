"""Pillow stays out because of CVE-2026-137940. Reads only uv.lock."""

import tomllib
from pathlib import Path

WHY = ("Pillow up to 13.0.0 has CVE-2026-137940, and pyRIS does not need it. It came with matplotlib, which pyxdaq asks for but does not use; "
       "pyproject.toml leaves it out for pyxdaq 0.8.0 (tool.uv.dependency-metadata). If pyxdaq has a new version, check whether its code "
       "uses matplotlib, and write its list of packages there. If something really needs Pillow, take a release with the fix (after 13.0.0) "
       "and remove this test.")


def test_lock_file_has_no_pillow():
    lock = tomllib.loads((Path(__file__).parents[1] / "uv.lock").read_text(encoding="utf-8"))
    names = {p["name"] for p in lock["package"]}
    assert "pyxdaq" in names, "pyxdaq is not in uv.lock any more, so its entry in pyproject.toml and this test can go."
    assert not (found := names & {"pillow", "matplotlib"}), f"uv.lock has {sorted(found)}. {WHY}"
