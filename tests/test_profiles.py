"""User profiles: everything back as it was saved, nothing of the animal, nothing of other profiles touched."""

import pytest
import yaml

from pyris.engine import optics as om
from pyris.engine import profiles
from pyris.engine.config import load_config, save_overrides, save_session


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "widefield.yaml"
    p.write_text(yaml.safe_dump({"file_prefix": "RIG", "laser": {"max_power_mw": 20}}), encoding="utf-8")
    return p


def _cfg(path):
    cfg = load_config(path)
    cfg["optics_file"] = str(path.with_name("optics.yaml"))
    return cfg


def test_all_settings_come_back(path):
    cfg = _cfg(path)
    cfg["acquisition"].update(roi=[424, 470, 1200, 1108], exposure_ms=7.5)
    cfg["camera_folders"] = ["D:/a", "E:/b"]
    cfg["display"]["channel_colors"] = {"ch525": "cyan", "ch610": "#ff8000"}
    cfg["session_info"].update(mouse_id="M-1", notes="n", experimenter="Zoë")
    optics = om.load_optics(cfg)
    optics["microscopes"][0]["name"] = "Mine"
    profiles.save("Zoë 1", cfg, optics)
    got = profiles.load("Zoë 1", path)
    want = {k: v for k, v in cfg.items() if not k.startswith("_")}
    want["session_info"] = {**want["session_info"], "mouse_id": "", "notes": ""}  # belong to the animal
    assert {k: v for k, v in got.items() if not k.startswith("_")} == want
    assert om.load_optics(got)["microscopes"][0]["name"] == "Mine"
    assert om.load_optics(_cfg(path))["microscopes"][0]["name"] != "Mine"
    assert profiles.names(path) == ["Zoë 1"] and profiles.exists("zoë 1", path)


def test_an_open_profile_leaves_the_rig_and_other_profiles_alone(path):
    cfg = _cfg(path)
    for name in ("A", "B"):
        profiles.save(name, cfg, om.load_optics(cfg))
    b = (profiles.folder("B", path) / "Standard.yaml").read_bytes()
    a = profiles.load("A", path)
    a["session_info"]["mouse_id"] = "M-2"
    a["session_info"]["experimenter"] = "me"
    a["acquisition"]["exposure_ms"] = 3.0  # not saved: only Update does that
    save_overrides(a, {"laser": {**a["laser"], "max_power_mw": 5}})
    save_session(a)
    om.save_optics(a, {**om.load_optics(a), "current": "other"})
    again = profiles.load("A", path)
    assert again["laser"]["max_power_mw"] == 5 and again["acquisition"]["exposure_ms"] != 3.0
    assert again["session_info"]["experimenter"] == "me" and again["session_info"]["mouse_id"] == ""
    assert om.load_optics(again)["current"] == "other"
    assert (profiles.folder("B", path) / "Standard.yaml").read_bytes() == b
    assert sorted(p.name for p in path.parent.iterdir()) == ["users", "widefield.yaml"]
    assert profiles.device_differences("A", path) == [("laser max power mw", 20, 5)]
    assert profiles.device_differences("B", path) == []


def test_device_settings_waiting_for_a_restart_are_saved(path):
    cfg = _cfg(path)
    cfg["_pending"] = {"file_prefix": "NEW"}
    profiles.save("A", cfg, None)
    assert profiles.load("A", path)["file_prefix"] == "NEW" and cfg["file_prefix"] == "RIG"


def test_computed_rate_is_no_change(path):
    cfg = _cfg(path)
    cfg["acquisition"]["enforce"] = "exposure"
    before = profiles.comparable(profiles.snapshot(cfg))
    cfg["acquisition"]["fps"] += 1
    assert profiles.comparable(profiles.snapshot(cfg)) == before
    cfg["acquisition"]["exposure_ms"] += 1
    assert profiles.comparable(profiles.snapshot(cfg)) != before


def test_names_damaged_files_and_delete(path):
    for bad in ("", " ", "../x", "a/b", "a" * 41, "x.", "CON", "nul.x", "a:b"):
        assert profiles.check_name(bad), bad
    for good in ("Anna", "Anna M. 2", "p-012_widefield"):
        assert not profiles.check_name(good), good
    profiles.folder("Bad", path).mkdir(parents=True)
    for i, text in enumerate(("a: [", "just text", "config: {laser: 3}")):
        (profiles.folder("Bad", path) / f"bad{i}.yaml").write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            profiles.load(f"Bad/bad{i}", path)
    profiles.save("A", _cfg(path), None)
    profiles.remember("A", path)
    assert profiles.last_used(path) == "A"
    kept = profiles.delete("A", path)
    assert kept.exists() and "A" not in profiles.names(path) and profiles.last_used(path) == ""
