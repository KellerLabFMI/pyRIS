"""The badge of the nightly security check (tools/security_note.py)."""

import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
TOOLS = str(ROOT / "tools")
sys.path.insert(0, TOOLS)
import security_note as note

sys.path.remove(TOOLS)  # its folder deeplabcut would pass for the package of that name in other tests


def test_a_night_that_failed_changes_the_badge_and_keeps_the_last_good_date(tmp_path):
    note.write(tmp_path, "a" * 40, "2026-12-27", failed=False)
    picture = (tmp_path / "security.svg").read_text(encoding="utf-8")
    assert "security: checked every night" in picture and note.GREEN in picture
    note.write(tmp_path, "b" * 40, "2026-12-28", failed=True)
    picture = (tmp_path / "security.svg").read_text(encoding="utf-8")
    assert "security: last check did not finish" in picture and note.YELLOW in picture
    text = (tmp_path / "security.md").read_text(encoding="utf-8")
    assert "2026-12-27, for aaaaaaa" in text and "bbbbbbb" not in text


def test_the_readme_shows_the_badge_and_leads_to_the_security_page():
    assert "pyRIS/coverage/security.svg)](SECURITY.md)" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "/security/advisories/new" in (ROOT / "SECURITY.md").read_text(encoding="utf-8")
