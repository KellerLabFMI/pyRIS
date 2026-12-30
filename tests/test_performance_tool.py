"""tools/performance.py: what it calls much slower. The measurements themselves run only there, not with the tests.
tools/speed_note.py: what is kept of it for each merge."""

import argparse
import csv
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from pyris import rigs

FILE = Path(__file__).parents[1] / "tools" / "performance.py"


def tool(name):
    spec = importlib.util.spec_from_file_location(name, FILE.with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


performance = tool("performance")


@pytest.fixture
def speed_note(monkeypatch):
    monkeypatch.setitem(sys.modules, "performance", performance)
    return tool("speed_note")


def compared(old, new, rounds=1, fixed=None):
    """old, new, fixed: a function that gives what a measurement gives, called once per round."""
    versions = {"old": old, "new": new, "fixed": fixed}
    c = performance.Comparison("old", "new", "fixed" if fixed else None, measure=lambda what, code: versions[code]())
    c.rounds(["window"], rounds)
    return c


@pytest.mark.parametrize("old, new, unit, slower", [
    (10, 12, "ms", False), (10, 13, "ms", True), (0.5, 0.9, "ms", False),  # a third of a millisecond is nothing
    (2.0, 2.6, "s", True), (0.2, 0.3, "s", False), (300, 320, "MB", False), (300, 400, "MB", True), (13, 10, "ms", False)])
def test_much_slower(old, new, unit, slower):
    c = compared(lambda: {f"x, {unit}": old}, lambda: {f"x, {unit}": new})
    assert bool(c.slower()) == slower and ("much more" in c.table()) == slower


def test_the_quickest_of_several_rounds_counts():
    busy = iter([100, 11, 90])  # other programs were busy twice
    c = compared(lambda: {"x, ms": 10}, lambda: {"x, ms": next(busy)}, rounds=3)
    assert not c.slower() and "+10 %" in c.table()


def test_live_images_do_not_repeat_at_the_pace_of_the_histogram():
    rng = np.random.default_rng(0)
    for images in ([(rng.gamma(2, 2000, (64, 64)) + 300).astype(np.uint16) for _ in range(4)], [(rng.gamma(2, 200, (64, 64)) - 100).astype(np.int16) for _ in range(4)]):
        shown = [performance._image(images, i, images[0].std() / 40) for i in range(70)]
        assert {x.dtype for x in shown} == {images[0].dtype} and max(x.max() for x in shown) < 60_000
        for apart in range(1, 64):  # so many images from one count to the next: another image, or at least 2 % brighter or darker
            for a, b in zip(shown, shown[apart:]):
                assert apart % 4 or abs(a.mean() - b.mean()) > 0.02 * images[0].std(), apart


def test_new_measurements_and_errors():
    c = compared(lambda: {"error": "no such thing"}, lambda: {"x, ms": 5})
    assert not c.slower() and not c.failed() and "| new |" in c.table()
    c = compared(lambda: {"x, ms": 5}, lambda: {"error": "ImportError: gone"})
    assert c.failed() == {"window": "ImportError: gone"} and "ImportError: gone" in c.table()


def test_a_measurement_runs_with_the_code_it_is_given():
    got = performance.run("find_reference", FILE.parents[1])
    assert got.get("error") is None and got["Find reference, one image, ms"] > 0
    assert "another pyRIS" in performance.run("find_reference", FILE.parent)["error"]  # there is none in that folder


def test_small_losses_that_add_up():
    c = compared(lambda: {"x, ms": 12.5}, lambda: {"x, ms": 13}, fixed=lambda: {"x, ms": 10})
    assert not c.slower() and c.crept() == ["x, ms"]  # reported, but the merge goes on
    assert "| +4 % | +30 % | **much more since the fixed version** |" in c.table()
    c = compared(lambda: {"x, ms": 12.5}, lambda: {"x, ms": 13}, fixed=lambda: {"error": "too old for this"})
    assert not c.crept() and not c.failed()


def test_note_of_a_merge(speed_note, tmp_path):
    def merge(pull, commit, old, new, fixed):
        result = {"before": "aaaaaaa", "fixed": "fffffff", "values": {"open rig, s": {"old": old, "new": new, "fixed": fixed}}}
        speed_note.add(tmp_path, result, pull, commit, "2026-12-24")
        return speed_note.comment(result)
    text = merge(1, "1111111", 2.0, 2.1, 2.0)
    assert "| open rig | 2.00 s | 2.10 s | +5 % | +5 % |" in text and "added up" not in text
    # another computer, twice as quick; the version before has lost something already
    assert "added up" in merge(2, "2222222", 1.2, 1.3, 1.0)
    merge(2, "2222222", 1.2, 1.3, 1.0)  # the same merge again
    merge(3, "3333333", 1.2, 1.2, None)  # the fixed version cannot do it
    with open(tmp_path / "history.csv", encoding="utf-8", newline="") as f:
        assert [(r["pull request"], r["now"], r["fixed"]) for r in csv.DictReader(f)] == [("1", "2.1", "2"), ("2", "1.3", "1"), ("3", "1.2", "")]
    lines = [line for line in (tmp_path / "README.md").read_text(encoding="utf-8").splitlines() if line.startswith("| 2026")]
    assert lines == ["| 2026-12-24 | #3 | fffffff | – |", "| 2026-12-24 | #2 | fffffff | **+30 %** |", "| 2026-12-24 | #1 | fffffff | +5 % |"]


def test_a_long_list_is_in_groups(speed_note, tmp_path):
    names = ["open rig1-wf-2c, s", "open widefield, s", "live images widefield, ms", "memory widefield, MB", "write 100 frames .wid, ms", "Playback, 20 frames, ms"]
    assert [performance.GROUPS.index(performance.group(n)) for n in (*names, "all pages widefield, s", "start to window, s")] == [0, 1, 2, 3, 4, 5, 1, 0]
    value = {"old": 2.0, "new": 2.0, "fixed": 2.0}
    lines = performance.table({n: value for n in names}, True).splitlines()
    assert len(lines) == 2 + len(names)  # a short one has no headings
    lines = performance.table({f"{n.rsplit(', ', 1)[0]} {k}, {n.rsplit(', ', 1)[1]}": value for k in range(2) for n in names}, True).splitlines()
    assert [line.split("**")[1] for line in lines if "**" in line] == list(performance.GROUPS)
    assert len({line.count("|") for line in lines}) == 1  # as many columns in every row
    speed_note.add(tmp_path, {"before": "a", "fixed": "f", "values": {n: value for n in names}}, 1, "1111111", "2026-12-27")
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert [line[3:] for line in text.splitlines() if line.startswith("## ")] == list(performance.GROUPS)
    assert "| Merged | Pull request | Fixed version | open widefield |" in text


def test_every_module_is_measured():
    """A new kind of recording in rigs.ENGINES needs a measurement on a setup of its own, whether a rig of the lab has it or not."""
    assert set(re.findall(r'_made\("[^"]+", "(\w+)"', FILE.read_text(encoding="utf-8"))) == set(rigs.ENGINES)


def test_parts_on_several_computers_give_one_result(tmp_path):
    parts = [performance.part(f"{k}/3") for k in (1, 2, 3)]
    assert sorted(x for p in parts for x in p) == sorted(performance.MEASURE)
    took = [sum(performance.SLOW.get(x, performance.OTHERS_S) for x in p) for p in parts]
    assert set(performance.SLOW) <= set(performance.MEASURE) and max(took) - min(took) <= performance.OTHERS_S
    with pytest.raises(argparse.ArgumentTypeError):
        performance.part("4/3")

    def result(name, new, failed=None, before="aaaaaaa"):
        return {"before": before, "fixed": "fffffff", "values": {name: {"old": 10.0, "new": new, "fixed": 10.0}}, "failed": failed or {}}
    whole = performance.joined([result("x, ms", 10.0), result("y, ms", 20.0, {"window": "ImportError: gone"})])
    text, code = performance.report(whole)
    assert code == 1 and "Much slower than before: y." in text and "ImportError: gone" in text and "| x |" in text
    assert performance.report(performance.joined([result("x, ms", 10.0), result("y, ms", 10.0, {"window": "gone"})]))[1] == 2
    assert performance.report(performance.joined([result("x, ms", 10.0), result("y, ms", 10.0)]))[1] == 0
    with pytest.raises(SystemExit):
        performance.joined([result("x, ms", 10.0), result("y, ms", 10.0, before="bbbbbbb")])


@pytest.mark.parametrize("name", [n for n, f in performance.MEASURE.items() if "_imitation" in f.__code__.co_names])
def test_what_borrows_from_the_tests_can_still_be_measured(name):
    """These use the imitated devices of tests/, so a change there or of a driver can break them. In the merge queue that would stop the merge."""
    got = performance.run(name, FILE.parents[1])
    assert "error" not in got and all(v > 0 for v in got.values()), got


def test_the_newest_merged_version_is_found_before_and_after_master_is_renamed(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.org", *args], cwd=tmp_path, check=True, capture_output=True)
    monkeypatch.setattr(performance, "HERE", tmp_path)
    git("init")
    git("commit", "--allow-empty", "-m", "first")
    with pytest.raises(SystemExit, match="--against"):
        performance.merged()
    git("update-ref", "refs/remotes/origin/master", "HEAD")
    assert performance.merged() == "refs/remotes/origin/master"
    git("update-ref", "refs/remotes/origin/main", "HEAD")  # fetched, and the old one is still there
    assert performance.merged() == "refs/remotes/origin/main"
