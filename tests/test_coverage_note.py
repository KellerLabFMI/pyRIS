"""The table of the test coverage (tools/coverage_note.py)."""

import sys
from pathlib import Path

TOOLS = str(Path(__file__).parents[1] / "tools")
sys.path.insert(0, TOOLS)
import coverage_note as note

sys.path.remove(TOOLS)  # its folder deeplabcut would pass for the package of that name in other tests


def report(**files):
    return {"files": {p: {"summary": {"num_statements": n, "covered_lines": c, "missing_lines": n - c}} for p, (n, c) in files.items()}}


FILES = {"src/pyris/main.py": (10, 5), "src/pyris/engine/a.py": (100, 100), "src/pyris/engine/ephys/b.py": (50, 40),
         "src\\pyris\\drivers\\led\\c.py": (40, 0)}


def test_folders_and_all():
    assert note.per_folder(report(**FILES)) == {"all": (200, 145), "drivers": (40, 0), "engine": (100, 100), "engine/ephys": (50, 40), "pyris": (10, 5)}


def test_only_every_line_is_100_percent():
    assert note.percent(99_999, 100_000) == 99.9 and note.percent(7, 7) == 100


def test_a_night_is_added_and_the_same_commit_replaced(tmp_path):
    note.add(tmp_path, report(**FILES), "a" * 40, "2026-12-27", failed=True)
    assert "Not all tests passed" in (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "tests: not all passing" in (tmp_path / "tests.svg").read_text(encoding="utf-8")
    note.add(tmp_path, report(**FILES), "a" * 40, "2026-12-27", failed=False)
    note.add(tmp_path, report(**{"src/pyris/main.py": (10, 9)}), "b" * 40, "2026-12-28", failed=False)
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "run 90.0 % of the code" in text and "Not all tests passed" not in text
    nights = text.split("## Night by night")[1]
    assert nights.index("bbbbbbb") < nights.index("aaaaaaa") and nights.count("aaaaaaa") == 1 and "72.5 %" in nights
    assert "90 %" in (tmp_path / "coverage.svg").read_text(encoding="utf-8")
    assert "tests: passing on Windows and Linux" in (tmp_path / "tests.svg").read_text(encoding="utf-8")


def test_the_colors_of_the_badges(tmp_path):
    for covered, failed, coverage, tests in (
            (90, False, note.GREEN, note.GREEN), (89, False, note.YELLOW, note.GREEN), (85, False, note.YELLOW, note.GREEN),
            (84, False, note.RED, note.GREEN), (95, True, note.GREEN, note.RED)):
        note.add(tmp_path, report(**{"src/pyris/main.py": (100, covered)}), "a" * 40, "2026-12-27", failed=failed)
        assert coverage in (tmp_path / "coverage.svg").read_text(encoding="utf-8")
        assert tests in (tmp_path / "tests.svg").read_text(encoding="utf-8")
