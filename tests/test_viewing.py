"""What a user has chosen in the data viewer is the same on every setup and without one."""

import copy

import pytest
import yaml

from pyris.engine import profiles, users, viewing
from pyris.engine.config import DEFAULTS
from pyris.engine.twophoton.settings import TWOPHOTON

ZOOM = [3.5, 2.0, 750, 400]


@pytest.fixture
def program(tmp_path):
    """program(user, defaults): the settings of a program that shows the data viewer."""
    def make(user="Anna", base=DEFAULTS, **more):
        cfg = {**copy.deepcopy(base), "_profile": user, "_users": str(tmp_path / "users"), **more}
        viewing.take(cfg)
        return cfg
    return make


def test_every_setup_has_the_sections(program):
    wide, two = program(), program(base=TWOPHOTON)
    assert all(wide[k] == two[k] == TWOPHOTON[k] and wide[k] is not TWOPHOTON[k] for k in viewing.SECTIONS)
    viewing.keep(wide)
    assert not viewing.file_of(wide).exists()  # nothing was chosen


def test_a_choice_on_one_setup_is_there_on_the_other(program):
    a = program(base=TWOPHOTON)
    a["stack3d"]["um_by_zoom"], a["stack3d"]["um_per_px"] = [[*ZOOM, 0.24, 0.57]], [0.24, 0.57]
    a["hologram"]["low"]["solid"] = 35
    a["display"]["responses"] = {"from_s": 2}
    a["display"]["channel_colors"] = {"ch525": "magenta"}  # belongs to the setup
    viewing.keep(a)
    b = program()
    assert b["stack3d"]["um_by_zoom"] == [[*ZOOM, 0.24, 0.57]] and b["hologram"]["low"]["solid"] == 35 and b["display"]["responses"] == {"from_s": 2}
    assert b["display"]["channel_colors"] == DEFAULTS["display"]["channel_colors"]
    assert program("Bruno")["stack3d"] == TWOPHOTON["stack3d"]
    assert program("Anna/opto")["hologram"]["low"]["solid"] == 35  # another profile of the same user
    assert users.names(viewing._root(a)) == ["Anna"]


def test_two_programs_that_are_open_at_the_same_time(program):
    a, b = program(), program()
    a["stack3d"]["um_by_zoom"], a["stack3d"]["um_per_px"] = [[*ZOOM, 0.24, 0.57]], [0.24, 0.57]
    viewing.keep(a)
    b["cells"]["likely"] = 0.7
    b["stack3d"]["um_by_zoom"] = [[1.0, 1.0, 750, 400, 0.1, 0.1]]
    viewing.keep(b)
    assert len(b["stack3d"]["um_by_zoom"]) == 2
    c = program()
    assert c["cells"]["likely"] == 0.7 and [v[:4] for v in c["stack3d"]["um_by_zoom"]] == [ZOOM, [1.0, 1.0, 750, 400]]
    c["stack3d"]["um_by_zoom"] = c["stack3d"]["um_by_zoom"][1:]  # forgotten
    viewing.keep(c)
    viewing.keep(a)
    assert [v[:4] for v in a["stack3d"]["um_by_zoom"]] == [v[:4] for v in program()["stack3d"]["um_by_zoom"]] == [[1.0, 1.0, 750, 400]]


def test_what_was_kept_before_is_taken_over(program, tmp_path):
    """From the program without a setup, and the sizes of a pixel from profiles. Other values of a profile are old defaults."""
    old = tmp_path / "users" / "Anna" / "rig4-2p" / "Standard.yaml"
    old.parent.mkdir(parents=True)
    old.write_text(yaml.safe_dump({"saved": "2026-12-25 10:00:00", "config": {"stack3d": {"spine_peak": 0.8, "um_by_zoom": [[1.0, 1.0, 750, 400, 0.1, 0.1]]}}}))
    (tmp_path / "viewer").mkdir()
    kept = tmp_path / "viewer" / "Anna.yaml"
    kept.write_text(yaml.safe_dump({"folder": "x", "stack3d": {"solid": True, "um_by_zoom": [[*ZOOM, 0.24, 0.57]], "um_per_px": [0.24, 0.57]}}))
    a = program(base=TWOPHOTON)
    s = a["stack3d"]
    assert s["solid"] and s["spine_peak"] == TWOPHOTON["stack3d"]["spine_peak"] and len(s["um_by_zoom"]) == 2 and s["um_per_px"] == [0.24, 0.57]
    viewing.keep(a)
    kept.unlink()
    assert program()["stack3d"] == s


def test_sizes_of_this_computer_are_added_to_a_file_from_the_nas(program, tmp_path):
    a = program()
    a["cells"]["likely"] = 0.7
    viewing.keep(a)
    (tmp_path / "viewer").mkdir()
    (tmp_path / "viewer" / "Anna.yaml").write_text(yaml.safe_dump({"stack3d": {"um_by_zoom": [[*ZOOM, 0.24, 0.57]], "um_per_px": [0.24, 0.57]}}))
    b = program()
    assert b["stack3d"]["um_by_zoom"] == [[*ZOOM, 0.24, 0.57]] and b["cells"]["likely"] == 0.7
    viewing.keep(b)
    (tmp_path / "viewer" / "Anna.yaml").unlink()
    assert program()["stack3d"]["um_per_px"] == [0.24, 0.57]


@pytest.mark.parametrize("text", ["stack3d: [\n", "stack3d: 3\ncells: {likely: much}\ndisplay: 4\n", "- 1\n"])
def test_a_spoiled_file_stops_nothing(program, text):
    file = viewing.file_of(program())
    file.parent.mkdir(parents=True)
    file.write_text(text)
    a = program()
    assert a["stack3d"] == TWOPHOTON["stack3d"] and a["cells"] == TWOPHOTON["cells"]
    a["cells"]["likely"] = 0.7
    viewing.keep(a)
    assert program()["cells"]["likely"] == 0.7


def test_a_profile_does_not_hold_them(program):
    a = program(base=TWOPHOTON)
    before = profiles.snapshot(a)
    a["stack3d"]["solid"], a["display"]["signals_keep_percent"] = True, 100
    assert profiles.snapshot(a) == before and "stack3d" not in before and "signals_keep_percent" not in before["display"]
