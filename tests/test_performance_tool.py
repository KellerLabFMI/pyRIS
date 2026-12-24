"""tools/performance.py: what it calls much slower. The measurements themselves run only there, not with the tests."""

import importlib.util
from pathlib import Path

import pytest

FILE = Path(__file__).parents[1] / "tools" / "performance.py"
spec = importlib.util.spec_from_file_location("performance", FILE)
performance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(performance)


def compared(old, new, rounds=1):
    """old, new: a function that gives what a measurement gives, called once per round."""
    c = performance.Comparison("old", "new", measure=lambda what, code: (old if code == "old" else new)())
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


def test_new_measurements_and_errors():
    c = compared(lambda: {"error": "no such thing"}, lambda: {"x, ms": 5})
    assert not c.slower() and not c.failed() and "| new |" in c.table()
    c = compared(lambda: {"x, ms": 5}, lambda: {"error": "ImportError: gone"})
    assert c.failed() == {"window": "ImportError: gone"} and "ImportError: gone" in c.table()


def test_a_measurement_runs_with_the_code_it_is_given():
    got = performance.run("find_reference", FILE.parents[1])
    assert got.get("error") is None and got["Find reference, one image, ms"] > 0
    assert "another pyRIS" in performance.run("find_reference", FILE.parent)["error"]  # there is none in that folder
