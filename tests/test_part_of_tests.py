"""The parts in which GitHub runs all tests: none is left out, and a merge waits for all of them."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("part_of_tests", ROOT / "tools" / "part_of_tests.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.mark.parametrize("of", [1, 2, 4, 7])
def test_every_file_is_in_exactly_one_part(of):
    every = tool.files()
    assert Path(__file__) in every
    parts = tool.parts(of, every)
    assert len(parts) == of and all(parts)
    assert sorted(f for p in parts for f in p) == every


def test_a_part_that_does_not_exist_is_refused():
    for which in ("0/4", "5/4"):
        with pytest.raises(SystemExit):
            tool.main(which)


@pytest.mark.parametrize("bad, code", [("", 0), ("def test_b(): assert False", 1), ("import nothing_of_this_name", 2)])
def test_a_part_fails_if_one_of_its_tests_does(tmp_path, monkeypatch, capfd, bad, code):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_good.py").write_text("def test_a(): pass")
    (tmp_path / "tests" / "test_other.py").write_text(f"{bad}\ndef test_c(): pass")
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "files", lambda f=tool.files: f(tmp_path))
    assert tool.main("1/1") == code
    assert "test_other" in capfd.readouterr().out


def test_the_checks_that_a_merge_needs_wait_for_all_parts():
    """GitHub counts a skipped check as passed, so the check itself must always run, and look at the parts."""
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))["jobs"]
    by_name = {j["name"]: j for j in jobs.values()}
    assert len(by_name) == len(jobs)
    old = by_name["Speed against master"]  # what the rules of the branch require until they are changed to "Speed"
    assert jobs[old["needs"]] is by_name["Speed"] and "always()" in old["if"] and old["steps"][0]["run"] == 'test "${{ needs.speed.result }}" = success'
    for system in ("Windows", "Linux"):
        check = by_name[f"All tests on {system}"]
        assert "always()" in check["if"]
        parts = jobs[check["needs"]]
        n = len(parts["strategy"]["matrix"]["part"])
        assert parts["strategy"]["matrix"]["part"] == list(range(1, n + 1)) and parts["strategy"]["fail-fast"] is False
        assert "tools/part_of_tests.py ${{ matrix.part }}/${{ strategy.job-total }}" in parts["steps"][-1]["run"]
        bash = check["steps"][0]["run"]
        for result, passed in (("success", True), ("failure", False), ("cancelled", False), ("skipped", False), ("", False)):
            if sys.platform != "win32":
                run = bash.replace(f"${{{{ needs.{check['needs']}.result }}}}", result)
                assert run != bash and (subprocess.run(["bash", "-ec", run], capture_output=True).returncode == 0) == passed
